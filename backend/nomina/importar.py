"""
Carga masiva de empleados desde Excel (plantilla de Kaizen).

Vista previa primero; con registrar=True crea los nuevos y, si se pide, actualiza los existentes (por documento).
Cada fila se valida con las mismas reglas de la ficha del empleado.
"""
import io
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction

from empresas.models import Sede

from .models import Empleado

# (columna, campo, ayuda)
AREAS = {"ADM": "ADM", "VEN": "VEN", "COS": "COS", "PRO": "COS", "OPE": "COS"}

COLUMNAS = [
    ("Nombres*", "nombres", ""), ("Apellidos*", "apellidos", ""),
    ("Tipo de documento", "tipo_documento", "CC, CE, PEP, PPT, PA o TI (vacío: CC)"),
    ("Documento*", "documento", "Solo números"), ("Cargo", "cargo", ""), ("Correo", "correo", "Para el desprendible"),
    ("Contrato", "contrato", "Indefinido, Fijo, Obra, Aprendizaje lectiva o Aprendizaje productiva (vacío: Indefinido)"),
    ("Fecha de ingreso*", "fecha_ingreso", "dd/mm/aaaa"), ("Fecha de retiro", "fecha_retiro", "dd/mm/aaaa"),
    ("Salario mensual*", "salario", "Sin puntos ni signos"), ("Salario integral", "salario_integral", "Sí / No"),
    ("Riesgo ARL", "clase_riesgo", "1 a 5 (vacío: 1)"),
    ("Área", "area", "Administración, Ventas o Costo (vacío: Administración)"), ("Centro de costo", "sede", "Nombre o código de la sede"),
    ("EPS", "eps", ""), ("Fondo de pensión", "fondo_pension", ""), ("Fondo de cesantías", "fondo_cesantias", ""),
    ("Caja (otro departamento)", "caja", "Vacío: la de la empresa"), ("Pensionado", "pensionado", "Sí / No"),
    ("Tiene dependientes", "dependientes", "Sí / No"), ("Medicina prepagada mensual", "medicina_prepagada", ""),
    ("Intereses de vivienda mensuales", "intereses_vivienda", ""), ("Aportes voluntarios / AFC", "aportes_voluntarios", ""),
]
TIPOS = {"CC": "13", "CE": "22", "PEP": "47", "PPT": "48", "PA": "41", "PASAPORTE": "41", "TI": "12"}
CONTRATOS = {"INDEFINIDO": "IND", "FIJO": "FIJ", "OBRA": "OBR", "OBRA O LABOR": "OBR", "APRENDIZAJE": "APR",
             "APRENDIZAJE LECTIVA": "APR", "APRENDIZAJE PRODUCTIVA": "APP"}
SI = {"SI", "S", "X", "1", "TRUE", "VERDADERO"}


def _norm(t):
    t = unicodedata.normalize("NFKD", str(t if t is not None else "")).encode("ascii", "ignore").decode()
    return " ".join(t.upper().replace("*", "").split())


@dataclass
class Resultado:
    nuevos: list = field(default_factory=list)
    actualizados: list = field(default_factory=list)
    sin_cambios: int = 0
    errores: list = field(default_factory=list)
    avisos: list = field(default_factory=list)

    def dict(self):
        return asdict(self)


def plantilla():
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Empleados"
    ws.append([c for c, _, _ in COLUMNAS])
    ws.append([a for _, _, a in COLUMNAS])
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F2A36")
    for c in ws[2]:
        c.font = Font(italic=True, color="5B6773", size=9)
    for i, (c, _, _) in enumerate(COLUMNAS, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = max(14, len(c) + 2)
    ws.freeze_panes = "A3"
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def _fecha(v):
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    for f in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(v).strip()[:10], f).date()
        except ValueError:
            pass
    raise ValueError(f"fecha «{v}» no válida (use dd/mm/aaaa)")


def _numero(v):
    if v in (None, ""):
        return Decimal("0")
    try:
        return Decimal(str(v).replace("$", "").replace(".", "").replace(",", ".").strip() if isinstance(v, str) else str(v)).quantize(Decimal("1"))
    except InvalidOperation:
        raise ValueError(f"valor «{v}» no válido")


def _fila(f, col, sedes):
    v = lambda campo: f[col[campo]] if campo in col and col[campo] < len(f) else None  # noqa: E731
    texto = lambda campo: " ".join(str(v(campo) or "").split())  # noqa: E731
    si = lambda campo: _norm(v(campo)) in SI  # noqa: E731
    datos = {
        "nombres": texto("nombres"), "apellidos": texto("apellidos"),
        "tipo_documento": TIPOS.get(_norm(v("tipo_documento")) or "CC") or "",
        "documento": "".join(ch for ch in str(v("documento") or "").split(".")[0] if ch.isalnum()),
        "cargo": texto("cargo"), "correo": texto("correo").lower(),
        "contrato": CONTRATOS.get(_norm(v("contrato")) or "INDEFINIDO", ""),
        "fecha_ingreso": _fecha(v("fecha_ingreso")), "fecha_retiro": _fecha(v("fecha_retiro")),
        "salario": _numero(v("salario")), "salario_integral": si("salario_integral"),
        "clase_riesgo": str(v("clase_riesgo") or "1").split(".")[0].strip(),
        "area": AREAS.get(_norm(v("area"))[:3] or "ADM", ""),
        "eps": texto("eps"), "fondo_pension": texto("fondo_pension"), "fondo_cesantias": texto("fondo_cesantias"),
        "caja": texto("caja"), "pensionado": si("pensionado"), "dependientes": si("dependientes"),
        "medicina_prepagada": _numero(v("medicina_prepagada")), "intereses_vivienda": _numero(v("intereses_vivienda")),
        "aportes_voluntarios": _numero(v("aportes_voluntarios")),
    }
    if not datos["tipo_documento"]:
        raise ValueError(f"tipo de documento «{v('tipo_documento')}» no válido")
    if not datos["area"]:
        raise ValueError(f"área «{v('area')}» no válida (Administración, Ventas o Costo)")
    if not datos["contrato"]:
        raise ValueError(f"contrato «{v('contrato')}» no válido")
    sede = _norm(v("sede"))
    datos["sede"] = None
    if sede:
        datos["sede"] = sedes.get(sede)
        if datos["sede"] is None:
            raise ValueError(f"centro de costo «{v('sede')}» no existe en la empresa")
    return datos


def importar(empresa, archivo, *, registrar=False, actualizar=False):
    import openpyxl

    r = Resultado()
    wb = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
    filas = list(wb.worksheets[0].iter_rows(values_only=True))
    if not filas:
        r.errores.append("El archivo está vacío.")
        return r
    titulos = [_norm(x) for x in filas[0]]
    col = {campo: titulos.index(_norm(c)) for c, campo, _ in COLUMNAS if _norm(c) in titulos}
    faltan = [c for c, campo, _ in COLUMNAS if c.endswith("*") and campo not in col]
    if faltan:
        r.errores.append("Faltan columnas: " + ", ".join(faltan) + ". Use la plantilla.")
        return r
    sedes = {}
    for s in Sede.objects.filter(empresa=empresa):
        sedes[_norm(s.nombre)] = s
        sedes[_norm(s.centro_costo)] = s
    existentes = {x.documento: x for x in Empleado.objects.filter(empresa=empresa)}
    vistos = set()
    with transaction.atomic():
        for n, f in enumerate(filas[1:], start=2):
            f = list(f or [])
            if not any(x not in (None, "") for x in f):
                continue
            if col["documento"] < len(f) and _norm(f[col["documento"]]) == "SOLO NUMEROS":
                continue  # fila de ayuda de la plantilla
            try:
                datos = _fila(f, col, sedes)
            except ValueError as e:
                r.errores.append(f"Fila {n}: {e}.")
                continue
            doc = datos["documento"]
            if not doc:
                r.errores.append(f"Fila {n}: falta el documento.")
                continue
            if doc in vistos:
                r.errores.append(f"Fila {n}: el documento {doc} está repetido en el archivo.")
                continue
            vistos.add(doc)
            actual = existentes.get(doc)
            emp = actual or Empleado(empresa=empresa)
            if actual and not actualizar:
                r.sin_cambios += 1
                continue
            for k, val in datos.items():
                setattr(emp, k, val)
            try:
                emp.full_clean()
            except ValidationError as e:
                detalle = "; ".join(f"{k}: {' '.join(v)}" for k, v in getattr(e, "message_dict", {"error": e.messages}).items())
                r.errores.append(f"Fila {n} ({datos['nombres']} {datos['apellidos']}): {detalle}")
                continue
            if registrar:
                emp.save()
            (r.actualizados if actual else r.nuevos).append(f"{doc} {datos['nombres']} {datos['apellidos']}")
        if registrar and r.errores:
            transaction.set_rollback(True)  # todo o nada: se corrige el archivo y se vuelve a subir
            r.avisos.append("No se registró nada porque hay filas con errores.")
    return r
