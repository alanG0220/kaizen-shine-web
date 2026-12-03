"""
Ingesta: ZIP de XML y listado Excel de la DIAN, cruzados por CUFE.

Reglas:
- Idempotente por CUFE (cargar dos veces no duplica).
- El XML original se guarda sin modificar.
- Todo documento del listado sin XML queda Pendiente ("falta XML").
"""
import io
import unicodedata
import zipfile
from dataclasses import dataclass, field

import openpyxl
from django.core.files.base import ContentFile
from django.db import transaction

from terceros.models import Tercero

from .lector_ubl import ErrorLector, leer
from .models import Documento, LineaDocumento

MAX_ARCHIVOS_ZIP = 20000
MAX_TAMANO_XML = 5 * 1024 * 1024


def _norm(texto):
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return " ".join(t.lower().replace("/", " ").split())


# Columnas del listado DIAN, mapeadas por nombre (pueden cambiar de orden).
COLUMNAS_LISTADO = {
    "cufe": ["cufe cude", "cufe", "cude"],
    "tipo": ["tipo de documento"],
    "prefijo": ["prefijo"],
    "folio": ["folio"],
    "fecha": ["fecha emision", "fecha de emision"],
    "nit_emisor": ["nit emisor"],
    "nombre_emisor": ["nombre emisor"],
    "nit_receptor": ["nit receptor"],
    "iva": ["iva"],
    "total": ["total"],
    "estado": ["estado"],
    "grupo": ["grupo"],
}
OBLIGATORIAS = ["cufe", "nit_emisor", "total", "grupo"]


@dataclass
class Resultado:
    nuevos: int = 0
    repetidos: int = 0
    errores: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    pendientes_sin_xml: int = 0
    xml_sin_listado: int = 0


def leer_listado_dian(contenido: bytes):
    """Devuelve (filas, columnas_faltantes). Solo documentos del grupo Recibido."""
    wb = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    filas = ws.iter_rows(values_only=True)
    encabezado = None
    for fila in filas:
        normal = [_norm(c) for c in fila]
        if any(n in ("cufe cude", "cufe") for n in normal):
            encabezado = normal
            break
    if encabezado is None:
        return [], list(COLUMNAS_LISTADO)
    idx, faltan = {}, []
    for clave, nombres in COLUMNAS_LISTADO.items():
        pos = next((encabezado.index(n) for n in nombres if n in encabezado), None)
        if pos is None:
            faltan.append(clave)
        else:
            idx[clave] = pos
    datos = []
    for fila in filas:
        if not fila or fila[idx.get("cufe", 0)] in (None, ""):
            continue
        reg = {k: fila[p] for k, p in idx.items()}
        if "grupo" in reg and _norm(reg["grupo"]) != "recibido":
            continue
        datos.append(reg)
    return datos, faltan


def _xml_del_zip(contenido: bytes):
    with zipfile.ZipFile(io.BytesIO(contenido)) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > MAX_ARCHIVOS_ZIP:
            raise ValueError("El ZIP tiene demasiados archivos")
        for info in infos:
            nombre = info.filename
            if info.file_size > MAX_TAMANO_XML * 4:
                continue
            if nombre.lower().endswith(".xml"):
                yield nombre, z.read(info)
            elif nombre.lower().endswith(".zip"):  # ZIP dentro de ZIP (común en el correo)
                yield from _xml_del_zip(z.read(info))


def _solo_digitos(nit):
    """Normaliza NIT: sin puntos, guiones ni DV (si viene '901000111-7' toma la parte antes del guion)."""
    base = str(nit or "").split("-")[0]
    return "".join(ch for ch in base if ch.isdigit())


@transaction.atomic
def guardar_factura(empresa, nombre_archivo, contenido, resultado: Resultado):
    try:
        f = leer(contenido)
    except ErrorLector as e:
        resultado.errores.append(f"{nombre_archivo}: {e}")
        return None
    if not f.cufe:
        resultado.errores.append(f"{nombre_archivo}: sin CUFE")
        return None
    # El CUFE pertenece a la empresa cuyo NIT es el receptor: si no coincide, no se carga.
    if _solo_digitos(f.receptor_nit) != _solo_digitos(empresa.nit):
        resultado.errores.append(
            f"{f.prefijo}{f.numero}: el NIT receptor ({f.receptor_nit or 'vacío'}) no es el de "
            f"{empresa.razon_social} ({empresa.nit}); no se cargó"
        )
        return None
    existente = Documento.objects.filter(empresa=empresa, cufe=f.cufe).first()
    if existente and existente.tiene_xml:
        resultado.repetidos += 1
        return existente

    tercero, _ = Tercero.objects.get_or_create(nit=f.proveedor_nit, defaults={"nombre": f.proveedor_nombre})
    if tercero.completar_desde(
        dv=f.proveedor_dv, responsabilidades=f.proveedor_responsabilidades, ciiu=f.proveedor_ciiu,
        municipio=f.proveedor_municipio, tipo_persona=f.proveedor_tipo_persona, nombre=f.proveedor_nombre,
    ):
        tercero.save()
    if tercero.faltantes:
        resultado.avisos.append(f"Proveedor {tercero.nombre} ({tercero.nit}): falta {', '.join(tercero.faltantes)}")
    doc = existente or Documento(empresa=empresa, cufe=f.cufe)
    doc.tercero = tercero
    doc.tipo, doc.prefijo, doc.numero, doc.fecha = f.tipo, f.prefijo, f.numero, f.fecha or None
    doc.subtotal, doc.iva, doc.inc, doc.total = f.subtotal, f.iva, f.inc, f.total
    doc.retenciones_informadas = f.retenciones_informadas
    doc.forma_pago, doc.vencimiento = f.forma_pago, f.vencimiento or None
    doc.tiene_xml = True
    if doc.estado == Documento.Estado.PENDIENTE and doc.motivo_pendiente == "Falta XML":
        doc.estado, doc.motivo_pendiente = Documento.Estado.IMPORTADO, ""
    doc.xml_original.save(f"{f.cufe[:40]}.xml", ContentFile(contenido), save=False)
    doc.save()
    doc.lineas.all().delete()
    LineaDocumento.objects.bulk_create(
        [
            LineaDocumento(
                documento=doc, orden=l.orden, descripcion=l.descripcion, cantidad=l.cantidad,
                base=l.base, iva=l.iva, tarifa_iva=l.tarifa_iva, inc=l.inc,
            )
            for l in f.lineas
        ]
    )
    for a in f.avisos:
        resultado.avisos.append(f"{f.prefijo}{f.numero}: {a}")
    resultado.nuevos += 1
    return doc


def registrar_fila_listado(empresa, fila, r: Resultado, cufes_listado: set):
    """
    Registra un documento del listado de recibidos de la DIAN (venga del Excel o de la
    sincronización por token). Si aún no tiene XML queda Pendiente "Falta XML".
    """
    if fila.get("nit_receptor") and _solo_digitos(fila["nit_receptor"]) != _solo_digitos(empresa.nit):
        r.errores.append(f"Listado: CUFE {str(fila['cufe'])[:12]}… es de otro receptor ({fila['nit_receptor']}); no se cargó")
        return None
    cufe = str(fila["cufe"]).strip()
    cufes_listado.add(cufe)
    doc, creado = Documento.objects.get_or_create(
        empresa=empresa,
        cufe=cufe,
        defaults={
            "prefijo": str(fila.get("prefijo") or ""),
            "numero": str(fila.get("folio") or ""),
            "total": fila.get("total") or 0,
            "estado": Documento.Estado.PENDIENTE,
            "motivo_pendiente": "Falta XML",
        },
    )
    if creado:
        nit = str(fila.get("nit_emisor") or "").strip()
        if nit:
            doc.tercero, _ = Tercero.objects.get_or_create(
                nit=nit, defaults={"nombre": str(fila.get("nombre_emisor") or "")}
            )
    if not doc.en_listado_dian or creado:
        doc.en_listado_dian = True
        doc.save()
    return doc


def importar(empresa, zip_bytes=None, listado_bytes=None) -> Resultado:
    r = Resultado()
    if zip_bytes:
        for nombre, contenido in _xml_del_zip(zip_bytes):
            guardar_factura(empresa, nombre, contenido, r)

    if listado_bytes:
        filas, faltan = leer_listado_dian(listado_bytes)
        if faltan:
            r.avisos.append("Columnas no encontradas en el listado DIAN: " + ", ".join(faltan))
        cufes_listado = set()
        for fila in filas:
            registrar_fila_listado(empresa, fila, r, cufes_listado)
        r.pendientes_sin_xml = Documento.objects.filter(
            empresa=empresa, cufe__in=cufes_listado, tiene_xml=False
        ).count()
        r.xml_sin_listado = (
            Documento.objects.filter(empresa=empresa, tiene_xml=True, en_listado_dian=False).count()
        )
    return r
