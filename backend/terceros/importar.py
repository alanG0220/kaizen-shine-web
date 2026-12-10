"""
Carga masiva de terceros desde Excel (catálogo global: un tercero existe una sola vez y lo usan todas las empresas).

Columnas (la primera fila con «NIT» y «Nombre» es el encabezado): NIT | DV | Nombre | Tipo persona | Dirección |
Municipio (código DANE) | Teléfono | Correo | Responsabilidades | CIIU | Declarante.
Si el NIT ya existe, solo se llenan los datos que le falten (no se pisa lo que ya tiene); con «actualizar» se
reemplazan por los del archivo.
"""
import io
from dataclasses import asdict, dataclass, field

from django.db import transaction

from .models import Tercero

COLUMNAS = {
    "nit": ("NIT", "NIT O CEDULA", "IDENTIFICACION", "DOCUMENTO", "NUMERO DE IDENTIFICACION"),
    "dv": ("DV", "DIGITO DE VERIFICACION", "DIGITO"),
    "nombre": ("NOMBRE", "RAZON SOCIAL", "NOMBRE O RAZON SOCIAL", "TERCERO"),
    "tipo_persona": ("TIPO PERSONA", "TIPO DE PERSONA", "PERSONA"),
    "direccion": ("DIRECCION",),
    "municipio": ("MUNICIPIO", "CODIGO DANE", "CIUDAD", "MUNICIPIO (CODIGO DANE)"),
    "telefono": ("TELEFONO", "CELULAR", "TELEFONOS"),
    "correo": ("CORREO", "EMAIL", "E-MAIL", "CORREO ELECTRONICO"),
    "responsabilidades": ("RESPONSABILIDADES", "RESPONSABILIDADES FISCALES"),
    "ciiu": ("CIIU", "ACTIVIDAD ECONOMICA", "ACTIVIDAD"),
    "declarante": ("DECLARANTE", "DECLARANTE DE RENTA"),
}


def _norm(v):
    from inventario.recetas import normalizar

    return normalizar(v).replace("(", "").replace(")", "").strip()


@dataclass
class Resultado:
    nuevos: list = field(default_factory=list)
    actualizados: list = field(default_factory=list)
    sin_cambios: int = 0
    errores: list = field(default_factory=list)

    def dict(self):
        return asdict(self)


def plantilla():
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Terceros"
    ws.append(["NIT", "DV", "Nombre", "Tipo persona", "Dirección", "Municipio (código DANE)", "Teléfono", "Correo",
               "Responsabilidades", "CIIU", "Declarante"])
    ws.append(["900000001", "", "Proveedor Ficticio SAS", "Jurídica", "Cra 1 # 2-3", "11001", "6010000000",
               "facturas@ficticio.co", "O-13;O-15", "4711", "Sí"])
    ws.append(["1020304050", "", "Persona Ficticia", "Natural", "", "05001", "", "", "R-99-PN", "", "No"])
    for col, ancho in zip("ABCDEFGHIJK", (14, 5, 36, 13, 26, 14, 14, 28, 18, 8, 11)):
        ws.column_dimensions[col].width = ancho
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def _txt(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


def _si(v):
    t = _norm(v)
    return True if t in ("SI", "S", "X", "TRUE", "1") else False if t in ("NO", "N", "FALSE", "0") else None


@transaction.atomic
def importar(archivo, registrar=False, actualizar=False):
    import openpyxl

    from empresas.plataforma import digito_verificacion

    r = Resultado()
    wb = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
    filas = [list(f) for f in wb.worksheets[0].iter_rows(values_only=True)]
    idx, inicio = None, 0
    for i, f in enumerate(filas[:15]):
        titulos = [_norm(x) for x in f]
        cand = {}
        for clave, nombres in COLUMNAS.items():
            for j, t in enumerate(titulos):
                if t in {_norm(n) for n in nombres}:
                    cand.setdefault(clave, j)
        if {"nit", "nombre"} <= cand.keys():
            idx, inicio = cand, i + 1
            break
    if idx is None:
        r.errores.append("No encontré los encabezados «NIT» y «Nombre». Descargue la plantilla.")
        return r
    vistos = set()
    for n, f in enumerate(filas[inicio:], start=inicio + 1):
        f = list(f) + [None] * 12
        val = lambda k: f[idx[k]] if k in idx else None  # noqa: E731
        nit = "".join(ch for ch in _txt(val("nit")).split("-")[0] if ch.isdigit())
        nombre = _txt(val("nombre"))
        if not nit and not nombre:
            continue
        if not nit or not nombre:
            r.errores.append(f"Fila {n}: falta el NIT o el nombre.")
            continue
        if nit in vistos:
            r.errores.append(f"Fila {n}: el NIT {nit} está repetido en el archivo.")
            continue
        vistos.add(nit)
        tipo = _norm(val("tipo_persona"))
        tipo = "1" if tipo.startswith(("J", "1")) else "2" if tipo.startswith(("N", "2")) else ""
        dv = _txt(val("dv"))[:1]
        if tipo == "1" or (not tipo and len(nit) == 9 and nit[0] in "89"):
            calculado = digito_verificacion(nit)
            if dv and dv != calculado:
                r.errores.append(f"Fila {n} ({nombre}): el DV de {nit} es {calculado}, no {dv}.")
                continue
            dv = calculado
        correo = _txt(val("correo")).lower()
        if correo and ("@" not in correo or " " in correo):
            r.errores.append(f"Fila {n} ({nombre}): correo no válido «{correo}».")
            continue
        datos = {"dv": dv, "nombre": nombre[:250], "tipo_persona": tipo, "direccion": _txt(val("direccion"))[:200],
                 "municipio": "".join(ch for ch in _txt(val("municipio")) if ch.isdigit())[:10],
                 "telefono": _txt(val("telefono"))[:50], "correo": correo[:254],
                 "responsabilidades": _txt(val("responsabilidades")).replace(",", ";")[:100],
                 "ciiu": _txt(val("ciiu"))[:10], "declarante": _si(val("declarante"))}
        t = Tercero.objects.filter(nit=nit).first()
        if t is None:
            r.nuevos.append(f"{nit} {nombre}")
            if registrar:
                Tercero.objects.create(nit=nit, **datos)
            continue
        cambios = {k: v for k, v in datos.items() if v not in ("", None) and (actualizar or getattr(t, k) in ("", None))
                   and getattr(t, k) != v}
        if not cambios:
            r.sin_cambios += 1
            continue
        r.actualizados.append(f"{nit} {t.nombre}: {', '.join(cambios)}")
        if registrar:
            for k, v in cambios.items():
                setattr(t, k, v)
            t.save()
    if r.errores and registrar:
        transaction.set_rollback(True)
        r.nuevos, r.actualizados = [], []
    return r
