"""
Ingesta: ZIP de XML y listado Excel de la DIAN, cruzados por CUFE.

Reglas:
- Idempotente por CUFE (cargar dos veces no duplica).
- El XML original se guarda sin modificar.
- Un documento que solo viene en el listado queda Importado con los totales del listado (base, IVA,
  impuesto al consumo, retenciones informadas y forma de pago): se puede causar a nivel de cuenta.
  Si su cuenta es de inventario (14), la causación pide el XML para registrarlo por producto.
"""
import io
import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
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
    "inc": ["inc", "impuesto nacional al consumo", "impoconsumo"],
    "rete_iva": ["rete iva", "reteiva"],
    "rete_renta": ["rete renta", "retefuente", "rete fuente"],
    "rete_ica": ["rete ica", "reteica"],
    "forma_pago": ["forma de pago"],
    "total": ["total"],
    "estado": ["estado"],
    "grupo": ["grupo"],
}
OBLIGATORIAS = ["cufe", "nit_emisor", "total", "grupo"]
OPCIONALES = {"inc", "rete_iva", "rete_renta", "rete_ica", "forma_pago"}  # no todas las versiones del Excel las traen


def _dinero(v):
    """Valor del listado: número, o texto con formato colombiano (1.234.567,89) o inglés (1,234,567.89)."""
    if v in (None, ""):
        return Decimal("0")
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(Decimal("0.01"))
    t = re.sub(r"[^\d,.-]", "", str(v))
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".") if len(t.split(",")[-1]) <= 2 else t.replace(",", "")
    try:
        return Decimal(t or "0").quantize(Decimal("0.01"))
    except InvalidOperation:
        return Decimal("0")


MESES_CORTOS = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sep": 9, "set": 9,
                "oct": 10, "nov": 11, "dic": 12, "jan": 1, "apr": 4, "aug": 8, "dec": 12}


def _fecha(v):
    """Fecha del listado: fecha de Excel, número de serie de Excel o texto (05-11-2026, 2026-11-05, 5/11/26, 05-nov-2026…)."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 20000 < v < 80000:  # serie de Excel (días desde 1899-12-30)
        return date(1899, 12, 30) + timedelta(days=int(v))
    t = str(v or "").strip().split(" ")[0].split("T")[0]
    for formato in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%Y/%m/%d", "%d-%m-%y", "%d/%m/%y", "%d.%m.%Y"):
        try:
            return datetime.strptime(t, formato).date()
        except ValueError:
            pass
    m = re.match(r"^(\d{1,2})[-/ .]([a-zA-Z]{3})[a-zA-Z.]*[-/ .](\d{2,4})$", t)
    if m and m.group(2).lower() in MESES_CORTOS:
        anio = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
        return date(anio, MESES_CORTOS[m.group(2).lower()], int(m.group(1)))
    return None


def _tipo(texto):
    t = _norm(texto)
    if "nota credito" in t:
        return Documento.Tipo.NOTA_CREDITO
    if "nota debito" in t:
        return Documento.Tipo.NOTA_DEBITO
    return Documento.Tipo.FACTURA


def _forma_pago(texto):
    t = _norm(texto)
    return "2" if t.startswith("credito") else "1" if t.startswith("contado") else ""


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
    # La factura más reciente del proveedor actualiza sus responsabilidades (así no se retiene a un autorretenedor nuevo).
    hay_mas_reciente = Documento.objects.filter(tercero=tercero, tiene_xml=True, fecha__gt=f.fecha).exists() if f.fecha else True
    if tercero.completar_desde(
        dv=f.proveedor_dv, responsabilidades=f.proveedor_responsabilidades, ciiu=f.proveedor_ciiu,
        municipio=f.proveedor_municipio, tipo_persona=f.proveedor_tipo_persona, nombre=f.proveedor_nombre,
        direccion=f.proveedor_direccion, correo=f.proveedor_correo, telefono=f.proveedor_telefono,
        actualizar_responsabilidades=not hay_mas_reciente,
    ):
        tercero.save()
        if tercero.responsabilidades_anteriores:
            resultado.avisos.append(f"Proveedor {tercero.nombre}: sus responsabilidades cambiaron de «{tercero.responsabilidades_anteriores}» "
                                    f"a «{tercero.responsabilidades}» según su factura {f.prefijo}{f.numero}. Revise sus retenciones.")
    if tercero.faltantes:
        resultado.avisos.append(f"Proveedor {tercero.nombre} ({tercero.nit}): falta {', '.join(tercero.faltantes)}")
    doc = existente or Documento(empresa=empresa, cufe=f.cufe)
    doc.tercero = tercero
    doc.tipo, doc.prefijo, doc.numero, doc.fecha = f.tipo, f.prefijo, f.numero, f.fecha or None
    doc.subtotal, doc.iva, doc.inc, doc.total = f.subtotal, f.iva, f.inc, f.total
    doc.retenciones_informadas = f.retenciones_informadas
    doc.forma_pago, doc.vencimiento = f.forma_pago, f.vencimiento or None
    doc.tiene_xml = True
    if existente and doc.estado in (Documento.Estado.PENDIENTE, Documento.Estado.PROPUESTO):
        # Venía del listado (o esperando el XML): vuelve a Importado para causarse con el detalle por producto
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
    if existente is None:  # si ya venía del listado, el XML solo lo completa
        resultado.nuevos += 1
    return doc


def registrar_fila_listado(empresa, fila, r: Resultado, cufes_listado: set):
    """
    Registra un documento del listado de recibidos de la DIAN (venga del Excel o de la
    sincronización por token). Sin XML queda Importado con los totales del listado, listo para
    causarse a nivel de cuenta; el XML, si llega después, completa el detalle por producto.
    """
    from empresas.plataforma import digito_verificacion

    if fila.get("nit_receptor") and _solo_digitos(fila["nit_receptor"]) != _solo_digitos(empresa.nit):
        r.errores.append(f"Listado: CUFE {str(fila['cufe'])[:12]}… es de otro receptor ({fila['nit_receptor']}); no se cargó")
        return None
    cufe = str(fila["cufe"]).strip()
    cufes_listado.add(cufe)
    doc, creado = Documento.objects.get_or_create(empresa=empresa, cufe=cufe)
    if creado:
        r.nuevos += 1
        nit = _solo_digitos(fila.get("nit_emisor"))
        if nit:
            doc.tercero, _ = Tercero.objects.get_or_create(
                nit=nit, defaults={"nombre": str(fila.get("nombre_emisor") or "")[:250]}
            )
            juridica = len(nit) == 9 and nit[0] in "89"  # NIT de persona jurídica
            if juridica and doc.tercero.completar_desde(dv=digito_verificacion(nit), tipo_persona="1"):
                doc.tercero.save()
    if not doc.tiene_xml:  # el XML manda: si ya llegó, el listado no pisa sus valores
        total = _dinero(fila.get("total"))
        iva, inc = _dinero(fila.get("iva")), _dinero(fila.get("inc"))
        doc.tipo = _tipo(fila.get("tipo"))
        doc.prefijo = str(fila.get("prefijo") or "")[:10]
        doc.numero = str(fila.get("folio") or "")[:30]
        doc.fecha = _fecha(fila.get("fecha")) or doc.fecha
        if doc.fecha is None and fila.get("fecha") not in (None, "") and len(r.avisos) < 20:
            r.avisos.append(f"No se entendió la fecha «{fila.get('fecha')}» del documento {doc.prefijo}{doc.numero}.")
        doc.total, doc.iva, doc.inc = total, iva, inc
        doc.subtotal = max(total - iva - inc, Decimal("0"))
        doc.retenciones_informadas = sum((_dinero(fila.get(k)) for k in ("rete_iva", "rete_renta", "rete_ica")), Decimal("0"))
        doc.forma_pago = _forma_pago(fila.get("forma_pago")) or doc.forma_pago
        if creado or (doc.estado == Documento.Estado.PENDIENTE and doc.motivo_pendiente == "Falta XML"):
            doc.estado, doc.motivo_pendiente = Documento.Estado.IMPORTADO, ""
    elif not creado:
        r.repetidos += 1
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
        faltan = [c for c in faltan if c not in OPCIONALES]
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
