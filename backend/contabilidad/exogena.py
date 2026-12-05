"""
Información exógena (medios magnéticos) desde la contabilidad, por tercero, lista para el prevalidador.

Nacional (DIAN, Título 3 de la Resolución 000227 de 2025 y sus modificaciones): formatos 1001 pagos y retenciones,
1003 retenciones que le practicaron, 1005 IVA descontable, 1006 IVA generado, 1007 ingresos, 1008 cuentas por cobrar
y 1009 cuentas por pagar.
Distrital (Bogotá, resolución anual de la Secretaría de Hacienda): compras a proveedores, ingresos por tercero y
retenciones de ICA practicadas.

Los conceptos y los topes son SUGERIDOS y quedan en la configuración de la empresa: el contador los revisa y ajusta
(cada año cambian las versiones de los formatos). Lo que no supera el tope se agrupa como cuantías menores
(tercero 222222222). El archivo sale en Excel con las columnas del formato, para copiar al prevalidador.
"""
import io
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Q

from .models import Comprobante, ConfiguracionExogena, Movimiento

CERO = Decimal("0")
CUANTIAS_MENORES = {"nit": "222222222", "nombre": "CUANTIAS MENORES", "tipo": "43"}

# Columnas de identificación comunes a los formatos nacionales
ID = ["Tipo de documento", "Número de identificación", "DV", "Primer apellido", "Segundo apellido", "Primer nombre",
      "Otros nombres", "Razón social", "Dirección", "Código departamento", "Código municipio", "País de residencia"]

FORMATOS = {
    "1001": {"nombre": "Pagos o abonos en cuenta y retenciones practicadas", "con_concepto": True,
             "valores": ["Pago o abono en cuenta deducible", "Pago o abono en cuenta no deducible", "IVA mayor valor del costo o gasto deducible",
                         "IVA mayor valor del costo o gasto no deducible", "Retención en la fuente practicada renta",
                         "Retención en la fuente asumida renta", "Retención en la fuente practicada IVA responsables",
                         "Retención en la fuente practicada IVA no domiciliados"]},
    "1003": {"nombre": "Retenciones en la fuente que le practicaron", "con_concepto": True,
             "valores": ["Valor acumulado del pago o abono sujeto a retención", "Retención que le practicaron"]},
    "1005": {"nombre": "IVA descontable", "con_concepto": False,
             "valores": ["Impuesto descontable", "IVA resultante por devoluciones en ventas anuladas, rescindidas o resueltas"]},
    "1006": {"nombre": "IVA generado", "con_concepto": False,
             "valores": ["Impuesto generado", "IVA recuperado en devoluciones en compras anuladas, rescindidas o resueltas", "Impuesto al consumo"]},
    "1007": {"nombre": "Ingresos recibidos", "con_concepto": True,
             "valores": ["Ingresos brutos recibidos", "Devoluciones, rebajas y descuentos"]},
    "1008": {"nombre": "Saldos de cuentas por cobrar al 31 de diciembre", "con_concepto": True, "valores": ["Saldo de cuentas por cobrar"]},
    "1009": {"nombre": "Saldos de cuentas por pagar al 31 de diciembre", "con_concepto": True, "valores": ["Saldo de cuentas por pagar"]},
    "D-COMPRAS": {"nombre": "Bogotá · Compras de bienes y servicios a proveedores", "con_concepto": False, "distrital": True,
                  "valores": ["Valor de las compras del año"]},
    "D-INGRESOS": {"nombre": "Bogotá · Ingresos por tercero", "con_concepto": False, "distrital": True,
                   "valores": ["Ingresos brutos", "Devoluciones"]},
    "D-RETEICA": {"nombre": "Bogotá · Retenciones de ICA practicadas", "con_concepto": False, "distrital": True,
                  "valores": ["Base de la retención", "Tarifa por mil", "Valor retenido"]},
}

# Conceptos sugeridos (prefijo de cuenta → concepto). Se copian a la empresa y el contador los valida.
MAPEO_SUGERIDO = [
    ("1001", "5105", "5001"), ("1001", "5205", "5001"), ("1001", "5110", "5002"), ("1001", "5210", "5002"),
    ("1001", "5195", "5016"), ("1001", "5120", "5005"), ("1001", "5220", "5005"), ("1001", "5135", "5004"),
    ("1001", "5235", "5004"), ("1001", "530520", "5006"), ("1001", "5115", "5016"), ("1001", "5", "5016"),
    ("1001", "6", "5007"), ("1001", "7", "5007"), ("1001", "14", "5007"), ("1001", "15", "5008"),
    ("1003", "135515", "1308"), ("1003", "135505", "1302"), ("1003", "135510", "1303"), ("1003", "135520", "1306"),
    ("1007", "41", "4001"), ("1007", "4210", "4003"), ("1007", "42", "4002"),
    ("1008", "1305", "1315"), ("1008", "1330", "1317"), ("1008", "1380", "1317"), ("1008", "1325", "1316"),
    ("1009", "22", "2201"), ("1009", "2335", "2203"), ("1009", "2380", "2203"), ("1009", "21", "2204"), ("1009", "2355", "2202"),
]
TOPES_SUGERIDOS = {"1001": 100000, "1003": 0, "1005": 500000, "1006": 500000, "1007": 500000, "1008": 1000000, "1009": 1000000,
                   "D-COMPRAS": 0, "D-INGRESOS": 0, "D-RETEICA": 0}
TOPE_DISTRITAL_UVT = 4  # compras a un proveedor desde 4 UVT en el año (AG 2025, Res. DDI-024115 de 2026)


def configuracion(empresa):
    c, creada = ConfiguracionExogena.objects.get_or_create(empresa=empresa)
    if creada or not c.mapeo:
        c.mapeo = [{"formato": f, "prefijo": p, "concepto": k} for f, p, k in MAPEO_SUGERIDO]
        c.topes = dict(TOPES_SUGERIDOS)
        c.save()
    return c


def _concepto(mapeo, formato, codigo):
    mejores = [m for m in mapeo if m["formato"] == formato and codigo.startswith(m["prefijo"])]
    return max(mejores, key=lambda m: len(m["prefijo"]))["concepto"] if mejores else None


def _movs(empresa, desde, hasta, prefijos, hasta_saldo=False):
    q = Q()
    for p in prefijos:
        q |= Q(cuenta__codigo__startswith=p)
    filtro = {"comprobante__fecha__lte": hasta} if hasta_saldo else {"comprobante__fecha__range": (desde, hasta)}
    return (Movimiento.objects.filter(q, comprobante__empresa=empresa, comprobante__estado=Comprobante.Estado.CONTABILIZADO, **filtro)
            .exclude(comprobante__clase="CIE").select_related("cuenta", "tercero"))


def _identificacion(t):
    """Columnas de identificación del tercero. Persona natural: el nombre se parte en apellidos y nombres (revisar)."""
    if t is None:
        return ["43", CUANTIAS_MENORES["nit"], "", "", "", "", "", CUANTIAS_MENORES["nombre"], "", "", "", "169"]
    natural = t.tipo_persona == "2" or (not t.tipo_persona and len(t.nit) != 9)
    muni = (t.municipio or "")[:5]
    fila = ["13" if natural else "31", t.nit, "" if natural else (t.dv or ""), "", "", "", "", "", t.direccion or "",
            muni[:2], muni[2:] if len(muni) == 5 else "", "169"]
    if natural:
        p = t.nombre.split()
        if len(p) >= 4:
            nombres, apellidos = p[:-2], p[-2:]
        elif len(p) == 3:
            nombres, apellidos = p[:1], p[1:]
        else:
            nombres, apellidos = p[:1], p[1:]
        fila[3] = apellidos[0] if apellidos else ""
        fila[4] = " ".join(apellidos[1:])
        fila[5] = nombres[0] if nombres else ""
        fila[6] = " ".join(nombres[1:])
    else:
        fila[7] = t.nombre
    return fila


def calcular(empresa, anio):
    """{formato: {(concepto, tercero_id): [valores...]}} antes de topes."""
    from tributario.models import TablaTarifas

    c = configuracion(empresa)
    desde, hasta = date(anio, 1, 1), date(anio, 12, 31)
    d = defaultdict(lambda: defaultdict(lambda: None))
    terceros = {}

    def suma(formato, concepto, tercero, idx, valor, n):
        if tercero is not None:
            terceros[tercero.id] = tercero
        clave = (concepto, tercero.id if tercero else None)
        if d[formato][clave] is None:
            d[formato][clave] = [CERO] * n
        d[formato][clave][idx] += valor

    # 1001: pagos (débitos al gasto, costo, activo) por tercero y concepto; retenciones practicadas por tercero
    retenciones = defaultdict(lambda: [CERO, CERO])
    for m in _movs(empresa, desde, hasta, ["2365", "2367"]):
        if m.tercero_id and not m.cuenta.codigo.startswith(("236505", "236575")):
            retenciones[m.tercero_id][0 if m.cuenta.codigo.startswith("2365") else 1] += m.credito - m.debito
            terceros[m.tercero_id] = m.tercero
    pagos_por_tercero = defaultdict(dict)
    for m in _movs(empresa, desde, hasta, ["5", "6", "7", "14", "15"]):
        if not m.tercero_id:
            continue
        k = _concepto(c.mapeo, "1001", m.cuenta.codigo)
        if k:
            suma("1001", k, m.tercero, 0, m.debito - m.credito, 8)
            pagos_por_tercero[m.tercero_id][k] = pagos_por_tercero[m.tercero_id].get(k, CERO) + m.debito - m.credito
    for tid, (ret, reteiva) in retenciones.items():
        conceptos = pagos_por_tercero.get(tid)
        k = max(conceptos, key=conceptos.get) if conceptos else "5016"  # la retención va con el concepto principal del tercero
        suma("1001", k, terceros[tid], 4, ret, 8)
        suma("1001", k, terceros[tid], 6, reteiva, 8)
    # 1003: retenciones que le practicaron (débitos a 1355)
    for m in _movs(empresa, desde, hasta, ["1355"]):
        if m.tercero_id and m.debito:
            k = _concepto(c.mapeo, "1003", m.cuenta.codigo) or "1308"
            base = sum((x.credito - x.debito for x in Movimiento.objects.filter(comprobante_id=m.comprobante_id, cuenta__codigo__startswith="4")), CERO)
            suma("1003", k, m.tercero, 0, base, 2)
            suma("1003", k, m.tercero, 1, m.debito - m.credito, 2)
    # 1005 / 1006: IVA por tercero
    for m in _movs(empresa, desde, hasta, ["2408"]):
        if not m.tercero_id:
            continue
        if m.cuenta.codigo.startswith("240810"):
            suma("1005", "", m.tercero, 0, m.debito - m.credito, 2)
        else:
            suma("1006", "", m.tercero, 0, m.credito - m.debito, 3)
    # 1007 y distrital de ingresos
    for m in _movs(empresa, desde, hasta, ["4"]):
        k = _concepto(c.mapeo, "1007", m.cuenta.codigo)
        if not k:
            continue
        devol = m.cuenta.codigo.startswith("4175")
        idx, valor = (1, m.debito - m.credito) if devol else (0, m.credito - m.debito)
        suma("1007", k, m.tercero, idx, valor, 2)
        suma("D-INGRESOS", "", m.tercero, idx, valor, 2)
    # 1008 / 1009: saldos al 31 de diciembre por tercero
    for formato, prefijos, signo in (("1008", ["13"], 1), ("1009", ["21", "22", "23"], -1)):
        for m in _movs(empresa, desde, hasta, prefijos, hasta_saldo=True):
            if formato == "1009" and m.cuenta.codigo.startswith(("2365", "2367", "2368")):
                continue  # las retenciones por pagar no son cuentas por pagar a terceros
            k = _concepto(c.mapeo, formato, m.cuenta.codigo)
            if k:
                suma(formato, k, m.tercero, 0, (m.debito - m.credito) * signo, 1)
    # Distrital: compras a proveedores y reteICA practicada
    for m in _movs(empresa, desde, hasta, ["5", "6", "7", "14", "15"]):
        if m.tercero_id:
            suma("D-COMPRAS", "", m.tercero, 0, m.debito - m.credito, 1)
    for m in _movs(empresa, desde, hasta, ["2368"]):
        if m.tercero_id:
            base = sum((x.debito - x.credito for x in Movimiento.objects.filter(
                comprobante_id=m.comprobante_id, cuenta__codigo__regex=r"^(5|6|7|14|15)")), CERO)
            suma("D-RETEICA", "", m.tercero, 0, base, 3)
            suma("D-RETEICA", "", m.tercero, 2, m.credito - m.debito, 3)
    uvt = (TablaTarifas.objects.filter(vigente_desde__year=anio).exclude(uvt=None).values_list("uvt", flat=True).first() or 0)
    return c, d, terceros, Decimal(uvt)


def generar(empresa, anio):
    """Filas por formato ya con topes aplicados y cuantías menores agrupadas."""
    c, d, terceros, uvt = calcular(empresa, anio)
    salida = {}
    for formato, filas in d.items():
        tope = Decimal(str(c.topes.get(formato, TOPES_SUGERIDOS.get(formato, 0)) or 0))
        if formato == "D-COMPRAS" and uvt:
            tope = max(tope, uvt * TOPE_DISTRITAL_UVT)
        resultado, menores = [], defaultdict(lambda: None)
        for (concepto, tid), valores in sorted(filas.items(), key=lambda x: (x[0][0], terceros[x[0][1]].nombre if x[0][1] else "")):
            if not any(valores):
                continue
            if formato == "D-RETEICA" and valores[0]:
                valores[1] = (valores[2] / valores[0] * 1000).quantize(Decimal("0.01"))
            if tid is None or (tope and max(abs(v) for v in valores) < tope):
                if formato.startswith("D-"):
                    continue  # en la distrital solo van los que superan el tope
                if menores[concepto] is None:
                    menores[concepto] = [CERO] * len(valores)
                menores[concepto] = [a + b for a, b in zip(menores[concepto], valores)]
                continue
            resultado.append({"concepto": concepto, "tercero": terceros[tid], "valores": valores})
        for concepto, valores in menores.items():
            if valores and any(valores):
                resultado.append({"concepto": concepto, "tercero": None, "valores": valores})
        salida[formato] = resultado
    return c, salida


def resumen(empresa, anio):
    c, salida = generar(empresa, anio)
    return {"anio": anio, "validada": bool(c.validada_en), "validada_por": c.validada_por.get_username() if c.validada_por_id else "",
            "formatos": [{"formato": f, "nombre": FORMATOS[f]["nombre"], "registros": len(salida.get(f, [])),
                          "totales": [sum((r["valores"][i] for r in salida.get(f, [])), CERO) for i in range(len(FORMATOS[f]["valores"]))],
                          "columnas": FORMATOS[f]["valores"], "distrital": FORMATOS[f].get("distrital", False)}
                         for f in FORMATOS if salida.get(f)],
            "personas_naturales": sum(1 for filas in salida.values() for r in filas if r["tercero"] and r["tercero"].tipo_persona != "1"
                                      and len(r["tercero"].nit) != 9)}


def excel(empresa, anio, formato=None):
    import openpyxl
    from openpyxl.styles import Font

    _, salida = generar(empresa, anio)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for f in [formato] if formato else FORMATOS:
        if not salida.get(f):
            continue
        spec = FORMATOS[f]
        ws = wb.create_sheet(f)
        ws.append([f"Formato {f} · {spec['nombre']} · año gravable {anio} · {empresa.razon_social} NIT {empresa.nit}"])
        ws.append(["Conceptos y topes sugeridos por Kaizen: verifíquelos contra la resolución vigente antes de presentar."])
        titulos = (["Concepto"] if spec["con_concepto"] else []) + ID + spec["valores"]
        ws.append(titulos)
        for celda in ws[3]:
            celda.font = Font(bold=True)
        for r in salida[f]:
            ws.append(([r["concepto"]] if spec["con_concepto"] else []) + _identificacion(r["tercero"]) + [float(v) for v in r["valores"]])
        for col in ws.columns:
            ws.column_dimensions[col[2].column_letter].width = 16
    if not wb.sheetnames:
        wb.create_sheet("Sin datos").append(["No hay información para el año."])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
