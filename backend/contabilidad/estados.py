"""
Estados financieros desde el libro: estado de situación financiera y estado de resultados, con comparativo.

- Situación financiera a una fecha de corte: saldos acumulados de las clases 1, 2 y 3. El resultado del ejercicio
  (clases 4 a 7 desde el 1 de enero del año del corte) y el de años anteriores que no tengan comprobante de cierre
  se muestran dentro del patrimonio, para que la ecuación cuadre aunque no se haya cerrado el año.
- Resultados entre dos fechas: clases 4 a 7 sin los comprobantes de cierre (que llevan los saldos a la 36).
- Corriente / no corriente por grupo del PUC (Decreto 2650). Es una clasificación por defecto: la política
  contable de cada empresa puede pedir reclasificar (p. ej. la porción de largo plazo de una obligación).
- Las cuentas de orden (8 y 9) no entran.
"""
import io
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Sum

from empresas.models import CuentaPUC

from .models import Clase, Movimiento

CERO = Decimal("0")

# (clave, título, grupos del PUC)
SECCIONES_SITUACION = [
    ("activo_corriente", "Activo corriente", ("11", "12", "13", "14")),
    ("activo_no_corriente", "Activo no corriente", ("15", "16", "17", "18", "19")),
    ("pasivo_corriente", "Pasivo corriente", ("21", "22", "23", "24", "25", "26", "28")),
    ("pasivo_no_corriente", "Pasivo no corriente", ("27", "29")),
    ("patrimonio", "Patrimonio", ("31", "32", "33", "34", "35", "36", "37", "38")),
]
# (clave, título, prefijos, signo para la utilidad: +1 suma, −1 resta)
SECCIONES_RESULTADOS = [
    ("ingresos_operacionales", "Ingresos operacionales", ("41",), 1),
    ("costo_ventas", "Costo de ventas y de producción", ("6", "7"), -1),
    ("gastos_administracion", "Gastos operacionales de administración", ("51",), -1),
    ("gastos_ventas", "Gastos operacionales de ventas", ("52",), -1),
    ("ingresos_no_operacionales", "Ingresos no operacionales", ("42", "43", "44", "45", "46", "47", "48", "49"), 1),
    ("gastos_no_operacionales", "Gastos no operacionales", ("53",), -1),
    ("impuesto_renta", "Impuesto de renta y complementarios", ("54",), -1),
    ("otros_gastos", "Otros gastos", ("55", "56", "57", "58", "59"), -1),
]
ACREEDORAS = ("2", "3", "4")


def _saldos(empresa, hasta, desde=None, sin_cierre=False, prefijos=("1", "2", "3", "4", "5", "6", "7")):
    """{codigo de la cuenta de movimiento: saldo en su naturaleza (positivo = normal)}."""
    qs = Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__fecha__lte=hasta)
    if desde:
        qs = qs.filter(comprobante__fecha__gte=desde)
    if sin_cierre:
        qs = qs.exclude(comprobante__clase=Clase.CIERRE)
    saldos = {}
    for r in qs.values("cuenta__codigo").annotate(d=Sum("debito"), c=Sum("credito")):
        codigo = r["cuenta__codigo"]
        if not codigo.startswith(prefijos):
            continue
        neto = (r["d"] or CERO) - (r["c"] or CERO)
        saldos[codigo] = -neto if codigo.startswith(ACREEDORAS) else neto
    return saldos


def _agrupar(saldos, prefijos, nivel, nombres):
    """Líneas de una sección: un renglón por grupo (2 dígitos) y, debajo, por cuenta al nivel pedido."""
    grupos = defaultdict(lambda: defaultdict(lambda: CERO))
    for codigo, v in saldos.items():
        if not codigo.startswith(prefijos) or not v:
            continue
        clave = codigo[:nivel] if nivel and len(codigo) > nivel else codigo
        grupos[codigo[:2]][clave] += v
    lineas = []
    for g in sorted(grupos):
        detalle = [{"codigo": c, "nombre": nombres.get(c, ""), "valor": v} for c, v in sorted(grupos[g].items()) if v]
        total = sum((d["valor"] for d in detalle), CERO)
        if total or detalle:
            lineas.append({"codigo": g, "nombre": nombres.get(g, ""), "valor": total,
                           "cuentas": detalle if nivel > 2 else []})
    return lineas


def _nombres(empresa):
    return dict(CuentaPUC.objects.filter(empresa=empresa).values_list("codigo", "nombre"))


def _utilidad(saldos):
    """Utilidad (positiva) o pérdida (negativa) de unas cuentas de resultado: ingresos − gastos − costos."""
    ingresos = sum((v for c, v in saldos.items() if c.startswith("4")), CERO)
    egresos = sum((v for c, v in saldos.items() if c.startswith(("5", "6", "7"))), CERO)
    return ingresos - egresos


def situacion(empresa, corte, nivel=4, nombres=None):
    nombres = nombres if nombres is not None else _nombres(empresa)
    inicio = date(corte.year, 1, 1)
    acumulados = _saldos(empresa, corte)
    balance = {c: v for c, v in acumulados.items() if c.startswith(("1", "2", "3"))}
    ejercicio = _utilidad(_saldos(empresa, corte, desde=inicio, prefijos=("4", "5", "6", "7")))
    anteriores = _utilidad({c: v for c, v in _saldos(empresa, date(corte.year - 1, 12, 31), prefijos=("4", "5", "6", "7")).items()})
    secciones = {}
    for clave, titulo, grupos, in SECCIONES_SITUACION:
        lineas = _agrupar(balance, grupos, nivel, nombres)
        if clave == "patrimonio":
            if anteriores:
                lineas.append({"codigo": "", "nombre": "Resultados de años anteriores sin comprobante de cierre",
                               "valor": anteriores, "cuentas": [], "calculado": True})
            if ejercicio:
                lineas.append({"codigo": "", "nombre": f"Resultado del ejercicio {corte.year} (no cerrado)",
                               "valor": ejercicio, "cuentas": [], "calculado": True})
        secciones[clave] = {"titulo": titulo, "lineas": lineas, "total": sum((x["valor"] for x in lineas), CERO)}
    t = {k: v["total"] for k, v in secciones.items()}
    totales = {"activo": t["activo_corriente"] + t["activo_no_corriente"],
               "pasivo": t["pasivo_corriente"] + t["pasivo_no_corriente"], "patrimonio": t["patrimonio"]}
    totales["pasivo_y_patrimonio"] = totales["pasivo"] + totales["patrimonio"]
    totales["diferencia"] = totales["activo"] - totales["pasivo_y_patrimonio"]
    return {"corte": corte, "secciones": secciones, "totales": totales, "cuadra": totales["diferencia"] == 0,
            "resultado_ejercicio": ejercicio}


def resultados(empresa, desde, hasta, nivel=4, nombres=None):
    nombres = nombres if nombres is not None else _nombres(empresa)
    saldos = _saldos(empresa, hasta, desde=desde, sin_cierre=True, prefijos=("4", "5", "6", "7"))
    secciones = {}
    for clave, titulo, prefijos, signo in SECCIONES_RESULTADOS:
        lineas = _agrupar(saldos, prefijos, nivel, nombres)
        secciones[clave] = {"titulo": titulo, "lineas": lineas, "total": sum((x["valor"] for x in lineas), CERO), "signo": signo}
    s = {k: v["total"] for k, v in secciones.items()}
    bruta = s["ingresos_operacionales"] - s["costo_ventas"]
    operacional = bruta - s["gastos_administracion"] - s["gastos_ventas"]
    antes = operacional + s["ingresos_no_operacionales"] - s["gastos_no_operacionales"] - s["otros_gastos"]
    neta = antes - s["impuesto_renta"]
    return {"desde": desde, "hasta": hasta, "secciones": secciones,
            "utilidades": {"bruta": bruta, "operacional": operacional, "antes_impuestos": antes, "neta": neta}}


def _restar_anio(f):
    try:
        return f.replace(year=f.year - 1)
    except ValueError:  # 29 de febrero
        return f.replace(year=f.year - 1, day=28)


def estados(empresa, corte, desde=None, nivel=4, comparar=True):
    """Los dos estados al corte y, si se pide, comparados: la situación financiera contra el cierre del año anterior
    (31 de diciembre, como la presentan las NIIF) y los resultados contra el mismo periodo del año anterior."""
    nombres = _nombres(empresa)
    desde = desde or date(corte.year, 1, 1)
    r = {"empresa": {"razon_social": empresa.razon_social, "nit": f"{empresa.nit}-{empresa.dv}" if empresa.dv else empresa.nit},
         "nivel": nivel, "situacion": situacion(empresa, corte, nivel, nombres),
         "resultados": resultados(empresa, desde, corte, nivel, nombres)}
    if comparar:
        r["situacion_anterior"] = situacion(empresa, date(corte.year - 1, 12, 31), nivel, nombres)
        r["resultados_anterior"] = resultados(empresa, _restar_anio(desde), _restar_anio(corte), nivel, nombres)
    return r


# --------------------------------------------------------------------------- mes a mes
MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
MAX_MESES = 24


def _meses(desde, corte):
    """[(inicio, fin, etiqueta)] de cada mes entre desde y corte (el primero y el último pueden ser parciales)."""
    import calendar

    salida, a, m = [], desde.year, desde.month
    while (a, m) <= (corte.year, corte.month):
        ini = max(date(a, m, 1), desde)
        fin = min(date(a, m, calendar.monthrange(a, m)[1]), corte)
        salida.append((ini, fin, f"{MESES[m - 1]} {a}"))
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    return salida


def _fusionar(por_mes):
    """[{clave: sección}] de cada mes → {clave: {titulo, lineas:[{…, valores:[…], cuentas:[…]}], totales:[…]}}."""
    n = len(por_mes)
    salida = {}
    for clave, sec0 in por_mes[0].items():
        lineas, orden = {}, []
        for i, secs in enumerate(por_mes):
            for x in secs[clave]["lineas"]:
                k = (x["codigo"], x["nombre"])
                if k not in lineas:
                    lineas[k] = {"codigo": x["codigo"], "nombre": x["nombre"], "calculado": x.get("calculado", False),
                                 "valores": [CERO] * n, "cuentas": {}}
                    orden.append(k)
                lineas[k]["valores"][i] = x["valor"]
                for c in x["cuentas"]:
                    cc = lineas[k]["cuentas"].setdefault(c["codigo"], {"codigo": c["codigo"], "nombre": c["nombre"], "valores": [CERO] * n})
                    cc["valores"][i] = c["valor"]
        orden.sort(key=lambda k: (k[0] == "", k[0]))  # las líneas calculadas del patrimonio al final
        salida[clave] = {"titulo": sec0["titulo"], "signo": sec0.get("signo"),
                         "lineas": [{**lineas[k], "cuentas": sorted(lineas[k]["cuentas"].values(), key=lambda c: c["codigo"])}
                                    for k in orden],
                         "totales": [secs[clave]["total"] for secs in por_mes]}
    return salida


def estados_mensuales(empresa, desde, corte, nivel=4):
    """Situación financiera al cierre de cada mes y resultados de cada mes, en columnas (más el total del periodo)."""
    nombres = _nombres(empresa)
    meses = _meses(desde, corte)[-MAX_MESES:]
    sit = [situacion(empresa, fin, nivel, nombres) for _, fin, _ in meses]
    res = [resultados(empresa, ini, fin, nivel, nombres) for ini, fin, _ in meses]
    total = resultados(empresa, meses[0][0], corte, nivel, nombres)
    res_fusion = _fusionar([r["secciones"] for r in res] + [total["secciones"]])
    return {
        "empresa": {"razon_social": empresa.razon_social, "nit": f"{empresa.nit}-{empresa.dv}" if empresa.dv else empresa.nit},
        "nivel": nivel, "mensual": True,
        "meses": [{"desde": i, "hasta": f, "etiqueta": e} for i, f, e in meses],
        "situacion": {"secciones": _fusionar([s["secciones"] for s in sit]),
                      "totales": {k: [s["totales"][k] for s in sit] for k in ("activo", "pasivo", "patrimonio", "pasivo_y_patrimonio", "diferencia")}},
        "resultados": {"secciones": res_fusion,  # la última columna es el total del periodo
                       "utilidades": {k: [r["utilidades"][k] for r in res] + [total["utilidades"][k]]
                                      for k in ("bruta", "operacional", "antes_impuestos", "neta")}},
    }


def excel_mensual(datos):
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    azul, gris = PatternFill("solid", fgColor="1B4965"), PatternFill("solid", fgColor="EBF3F8")
    pesos = '#,##0;[Red]-#,##0'
    e = datos["empresa"]
    etiquetas = [m["etiqueta"] for m in datos["meses"]]

    def hoja(ws, titulo, columnas, secciones, orden, filas_total):
        for i, t in enumerate((e["razon_social"], f"NIT {e['nit']}", titulo), start=1):
            ws.cell(row=i, column=1, value=t).font = Font(bold=True, size=13 if i == 1 else 11)
        for j, t in enumerate(["Código", "Cuenta"] + columnas, start=1):
            c = ws.cell(row=5, column=j, value=t)
            c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), azul, Alignment(horizontal="center")
        ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 12, 48
        for j in range(len(columnas)):
            ws.column_dimensions[get_column_letter(3 + j)].width = 15
        ws.freeze_panes = "C6"
        fila = 6

        def valores(fila, vs, negrita=False):
            for j, v in enumerate(vs):
                c = ws.cell(row=fila, column=3 + j, value=float(v))
                c.number_format, c.font = pesos, Font(bold=negrita)

        for clave, total_txt, total_vals in orden:
            if clave:
                sec = secciones[clave]
                ws.cell(row=fila, column=1, value=sec["titulo"]).font = Font(bold=True)
                ws.cell(row=fila, column=1).fill = gris
                fila += 1
                for x in sec["lineas"]:
                    ws.cell(row=fila, column=1, value=x["codigo"]).font = Font(bold=True)
                    ws.cell(row=fila, column=2, value=x["nombre"]).font = Font(bold=True)
                    valores(fila, x["valores"], True)
                    fila += 1
                    for c in x["cuentas"]:
                        ws.cell(row=fila, column=1, value=c["codigo"])
                        ws.cell(row=fila, column=2, value=f"   {c['nombre']}")
                        valores(fila, c["valores"])
                        fila += 1
                ws.cell(row=fila, column=2, value=f"Total {sec['titulo'].lower()}").font = Font(bold=True)
                valores(fila, sec["totales"], True)
                fila += 2
            if total_txt:
                ws.cell(row=fila, column=2, value=total_txt).font = Font(bold=True)
                valores(fila, total_vals, True)
                fila += 2

    s = datos["situacion"]
    t = s["totales"]
    hoja(wb.active, "Estado de situación financiera mes a mes (al cierre de cada mes)", etiquetas, s["secciones"], [
        ("activo_corriente", None, None), ("activo_no_corriente", "TOTAL ACTIVO", t["activo"]),
        ("pasivo_corriente", None, None), ("pasivo_no_corriente", "TOTAL PASIVO", t["pasivo"]),
        ("patrimonio", "TOTAL PASIVO Y PATRIMONIO", t["pasivo_y_patrimonio"])], None)
    wb.active.title = "Situación mes a mes"
    r = datos["resultados"]
    u = r["utilidades"]
    ws = wb.create_sheet("Resultados mes a mes")
    hoja(ws, "Estado de resultados mes a mes", etiquetas + ["Total"], r["secciones"], [
        ("ingresos_operacionales", None, None), ("costo_ventas", "UTILIDAD BRUTA", u["bruta"]),
        ("gastos_administracion", None, None), ("gastos_ventas", "UTILIDAD OPERACIONAL", u["operacional"]),
        ("ingresos_no_operacionales", None, None), ("gastos_no_operacionales", None, None),
        ("otros_gastos", "UTILIDAD ANTES DE IMPUESTOS", u["antes_impuestos"]),
        ("impuesto_renta", "UTILIDAD (PÉRDIDA) NETA", u["neta"])], None)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


# --------------------------------------------------------------------------- Excel
def excel(datos):
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = openpyxl.Workbook()
    azul = PatternFill("solid", fgColor="1B4965")
    gris = PatternFill("solid", fgColor="EBF3F8")
    linea = Border(top=Side(style="thin", color="1B4965"))
    pesos = '#,##0;[Red]-#,##0'
    comp = "situacion_anterior" in datos
    e = datos["empresa"]

    def encabezado(ws, titulo, subtitulo, columnas):
        for i, t in enumerate((e["razon_social"], f"NIT {e['nit']}", titulo, subtitulo), start=1):
            ws.cell(row=i, column=1, value=t).font = Font(bold=i in (1, 3), size=13 if i == 1 else 11)
        fila = 6
        for j, t in enumerate(columnas, start=1):
            c = ws.cell(row=fila, column=j, value=t)
            c.font, c.fill = Font(bold=True, color="FFFFFF"), azul
            c.alignment = Alignment(horizontal="center")
        ws.column_dimensions["A"].width = 12
        ws.column_dimensions["B"].width = 52
        for col in "CDE":
            ws.column_dimensions[col].width = 18
        return fila + 1

    def valor(ws, fila, col, v, negrita=False):
        c = ws.cell(row=fila, column=col, value=float(v) if v is not None else None)
        c.number_format = pesos
        c.font = Font(bold=negrita)

    def seccion(ws, fila, sec, sec_ant):
        ws.cell(row=fila, column=1, value=sec["titulo"]).font = Font(bold=True)
        ws.cell(row=fila, column=1).fill = gris
        ws.cell(row=fila, column=2).fill = gris
        fila += 1
        ant = {(x["codigo"], x["nombre"]): x["valor"] for x in (sec_ant or {}).get("lineas", [])}
        ant_c = {c["codigo"]: c["valor"] for x in (sec_ant or {}).get("lineas", []) for c in x["cuentas"]}
        for x in sec["lineas"]:
            ws.cell(row=fila, column=1, value=x["codigo"]).font = Font(bold=True)
            ws.cell(row=fila, column=2, value=x["nombre"]).font = Font(bold=True)
            valor(ws, fila, 3, x["valor"], True)
            if comp:
                valor(ws, fila, 4, ant.get((x["codigo"], x["nombre"]), CERO), True)
            fila += 1
            for c in x["cuentas"]:
                ws.cell(row=fila, column=1, value=c["codigo"])
                ws.cell(row=fila, column=2, value=f"   {c['nombre']}")
                valor(ws, fila, 3, c["valor"])
                if comp:
                    valor(ws, fila, 4, ant_c.get(c["codigo"], CERO))
                fila += 1
        ws.cell(row=fila, column=2, value=f"Total {sec['titulo'].lower()}").font = Font(bold=True)
        valor(ws, fila, 3, sec["total"], True)
        if comp:
            valor(ws, fila, 4, (sec_ant or {}).get("total", CERO), True)
        for col in range(2, 5 if comp else 4):
            ws.cell(row=fila, column=col).border = linea
        return fila + 2

    def total(ws, fila, texto, v, v_ant):
        ws.cell(row=fila, column=2, value=texto).font = Font(bold=True)
        valor(ws, fila, 3, v, True)
        if comp:
            valor(ws, fila, 4, v_ant, True)
        return fila + 2

    def firmas(ws, fila):
        for j, t in enumerate(("Representante legal", "Contador público (T.P.)", "Revisor fiscal (T.P.)")):
            ws.cell(row=fila + 2, column=2 + j, value="______________________")
            ws.cell(row=fila + 3, column=2 + j, value=t)

    s = datos["situacion"]
    ws = wb.active
    ws.title = "Situación financiera"
    cols = ["Código", "Cuenta", f"{s['corte']:%d/%m/%Y}"] + ([f"{datos['situacion_anterior']['corte']:%d/%m/%Y}"] if comp else [])
    fila = encabezado(ws, "Estado de situación financiera", f"Al {s['corte']:%d/%m/%Y} (cifras en pesos colombianos)", cols)
    sa = datos.get("situacion_anterior", {}).get("secciones", {})
    ta = datos.get("situacion_anterior", {}).get("totales", {})
    for clave in ("activo_corriente", "activo_no_corriente"):
        fila = seccion(ws, fila, s["secciones"][clave], sa.get(clave))
    fila = total(ws, fila, "TOTAL ACTIVO", s["totales"]["activo"], ta.get("activo"))
    for clave in ("pasivo_corriente", "pasivo_no_corriente"):
        fila = seccion(ws, fila, s["secciones"][clave], sa.get(clave))
    fila = total(ws, fila, "TOTAL PASIVO", s["totales"]["pasivo"], ta.get("pasivo"))
    fila = seccion(ws, fila, s["secciones"]["patrimonio"], sa.get("patrimonio"))
    fila = total(ws, fila, "TOTAL PASIVO Y PATRIMONIO", s["totales"]["pasivo_y_patrimonio"], ta.get("pasivo_y_patrimonio"))
    firmas(ws, fila)

    r = datos["resultados"]
    ra = datos.get("resultados_anterior", {})
    ws = wb.create_sheet("Resultados")
    cols = ["Código", "Cuenta", f"{r['desde']:%d/%m/%Y} a {r['hasta']:%d/%m/%Y}"] + (
        [f"{ra['desde']:%d/%m/%Y} a {ra['hasta']:%d/%m/%Y}"] if comp else [])
    fila = encabezado(ws, "Estado de resultados", f"Del {r['desde']:%d/%m/%Y} al {r['hasta']:%d/%m/%Y} (cifras en pesos colombianos)", cols)
    sec, seca, u, ua = r["secciones"], ra.get("secciones", {}), r["utilidades"], ra.get("utilidades", {})
    pasos = [("ingresos_operacionales", None), ("costo_ventas", ("UTILIDAD BRUTA", "bruta")),
             ("gastos_administracion", None), ("gastos_ventas", ("UTILIDAD OPERACIONAL", "operacional")),
             ("ingresos_no_operacionales", None), ("gastos_no_operacionales", None),
             ("otros_gastos", ("UTILIDAD ANTES DE IMPUESTOS", "antes_impuestos")),
             ("impuesto_renta", ("UTILIDAD (PÉRDIDA) NETA DEL EJERCICIO", "neta"))]
    for clave, subtotal in pasos:
        if sec[clave]["lineas"] or (comp and seca.get(clave, {}).get("lineas")):
            fila = seccion(ws, fila, sec[clave], seca.get(clave))
        if subtotal:
            fila = total(ws, fila, subtotal[0], u[subtotal[1]], ua.get(subtotal[1]))
    firmas(ws, fila)
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
