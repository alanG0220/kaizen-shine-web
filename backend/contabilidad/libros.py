"""
Libros contables desde el libro de comprobantes.

- Auxiliar agrupado: de una cuenta (o de un grupo: 13, 1305, 220505…), saldo inicial, débitos, créditos y saldo
  final por mes, por tercero o por mes y tercero.
- Mayor y balances: por cuenta (4 dígitos por defecto), saldo inicial, movimientos y saldo final de cada mes.
- Diario: por mes y tipo de comprobante, débitos y créditos de cada cuenta.
Todos se descargan en Excel.
"""
import io
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Sum
from django.db.models.functions import TruncMonth

from empresas.models import CuentaPUC

from .models import Clase, Movimiento
from .servicios import naturaleza_debito

CERO = Decimal("0")
MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
         "Noviembre", "Diciembre"]


def _mes(f):
    return f"{MESES[f.month - 1]} {f.year}"


def _base(empresa, codigo="", cuenta_desde="", cuenta_hasta=""):
    from .servicios import filtrar_rango

    qs = Movimiento.objects.filter(comprobante__empresa=empresa)
    qs = qs.filter(cuenta__codigo__startswith=codigo) if codigo else qs
    return filtrar_rango(empresa, qs, cuenta_desde, cuenta_hasta)


def auxiliar_agrupado(empresa, codigo, desde, hasta, agrupar="mes_tercero", tercero=None, cuenta_desde="", cuenta_hasta=""):
    """
    Filas por cuenta de movimiento y grupo (mes, tercero o mes y tercero): saldo inicial, débitos, créditos, final.
    El saldo inicial de cada grupo es el que traía antes de «desde» (por tercero cuando se agrupa por tercero).
    """
    if agrupar not in ("mes", "tercero", "mes_tercero"):
        raise ValueError("Agrupe por mes, tercero o mes y tercero.")
    base = _base(empresa, codigo, cuenta_desde, cuenta_hasta)
    if tercero is not None:
        base = base.filter(tercero=tercero)
    por_tercero = agrupar in ("tercero", "mes_tercero")
    claves_t = ["tercero_id", "tercero__nit", "tercero__nombre"] if por_tercero else []
    previos = defaultdict(lambda: CERO)
    for r in base.filter(comprobante__fecha__lt=desde).values("cuenta__codigo", *claves_t).annotate(
            d=Sum("debito"), c=Sum("credito")):
        previos[(r["cuenta__codigo"], r.get("tercero_id"))] += (r["d"] or CERO) - (r["c"] or CERO)
    periodo = base.filter(comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta)
    campos = ["cuenta__codigo", "cuenta__nombre", *claves_t]
    if agrupar != "tercero":
        periodo = periodo.annotate(mes=TruncMonth("comprobante__fecha"))
        campos.append("mes")
    movs = list(periodo.values(*campos).annotate(d=Sum("debito"), c=Sum("credito")))
    nombres = dict(CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=codigo or "").values_list("codigo", "nombre"))
    terceros = {}
    for r in movs:
        if por_tercero:
            terceros[r["tercero_id"]] = (r["tercero__nit"] or "", r["tercero__nombre"] or "Sin tercero")
    # Cuentas/terceros con saldo previo y sin movimiento en el rango también aparecen (en el primer mes)
    con_mov = {(r["cuenta__codigo"], r.get("tercero_id")) for r in movs}
    if por_tercero:
        from terceros.models import Tercero

        faltan = {t for (_, t), v in previos.items() if v and t is not None and t not in terceros}
        for t in Tercero.objects.filter(pk__in=faltan).values("id", "nit", "nombre"):
            terceros[t["id"]] = (t["nit"], t["nombre"])
        terceros.setdefault(None, ("", "Sin tercero"))
    for (cuenta, t), v in previos.items():
        if v and (cuenta, t) not in con_mov:
            fila = {"cuenta__codigo": cuenta, "cuenta__nombre": nombres.get(cuenta, ""), "d": CERO, "c": CERO}
            if por_tercero:
                fila.update(tercero_id=t)
            if agrupar != "tercero":
                fila["mes"] = date(desde.year, desde.month, 1)
            movs.append(fila)
    orden = lambda r: (r["cuenta__codigo"], terceros.get(r.get("tercero_id"), ("", ""))[1] if por_tercero else "",  # noqa: E731
                       r.get("mes") or date.min)
    filas, saldo = [], dict(previos)
    for r in sorted(movs, key=orden):
        cuenta, t = r["cuenta__codigo"], r.get("tercero_id")
        signo = 1 if naturaleza_debito(cuenta) else -1
        llave = (cuenta, t)
        inicial = saldo.get(llave, CERO)
        final = inicial + (r["d"] or CERO) - (r["c"] or CERO)
        saldo[llave] = final
        fila = {"cuenta": cuenta, "nombre_cuenta": r["cuenta__nombre"] or nombres.get(cuenta, ""),
                "saldo_inicial": inicial * signo, "debitos": r["d"] or CERO, "creditos": r["c"] or CERO,
                "saldo_final": final * signo}
        if agrupar != "tercero":
            m = r["mes"].date() if hasattr(r["mes"], "date") else r["mes"]
            fila["mes"] = m.strftime("%Y-%m")
            fila["mes_nombre"] = _mes(m)
        if por_tercero:
            fila["nit"], fila["tercero"] = terceros.get(t, ("", "Sin tercero"))
        filas.append(fila)
    totales = {"debitos": sum((f["debitos"] for f in filas), CERO), "creditos": sum((f["creditos"] for f in filas), CERO)}
    return {"cuenta": codigo, "desde": desde, "hasta": hasta, "agrupar": agrupar, "filas": filas, "totales": totales}


def mayor_y_balances(empresa, anio, nivel=4, cuenta_desde="", cuenta_hasta=""):
    """Por cuenta (al nivel pedido) y mes del año: saldo inicial, débitos, créditos y saldo final."""
    inicio = date(anio, 1, 1)
    base = _base(empresa, "", cuenta_desde, cuenta_hasta)
    saldo = defaultdict(lambda: CERO)
    for r in base.filter(comprobante__fecha__lt=inicio).values("cuenta__codigo").annotate(d=Sum("debito"), c=Sum("credito")):
        saldo[r["cuenta__codigo"][:nivel]] += (r["d"] or CERO) - (r["c"] or CERO)
    movs = defaultdict(lambda: [CERO, CERO])
    for r in (base.filter(comprobante__fecha__gte=inicio, comprobante__fecha__lte=date(anio, 12, 31))
              .annotate(mes=TruncMonth("comprobante__fecha")).values("cuenta__codigo", "mes")
              .annotate(d=Sum("debito"), c=Sum("credito"))):
        m = r["mes"].month
        k = (r["cuenta__codigo"][:nivel], m)
        movs[k][0] += r["d"] or CERO
        movs[k][1] += r["c"] or CERO
    nombres = dict(CuentaPUC.objects.filter(empresa=empresa).values_list("codigo", "nombre"))
    cuentas = sorted({k for k, v in saldo.items() if v} | {k for k, _ in movs})
    filas = []
    for c in cuentas:
        signo = 1 if naturaleza_debito(c) else -1
        meses = []
        s = saldo[c]
        for m in range(1, 13):
            d, cr = movs.get((c, m), (CERO, CERO))
            inicial = s
            s = s + d - cr
            if d or cr or inicial:
                meses.append({"mes": m, "mes_nombre": MESES[m - 1], "saldo_inicial": inicial * signo, "debitos": d,
                              "creditos": cr, "saldo_final": s * signo})
        if meses:
            filas.append({"cuenta": c, "nombre": nombres.get(c, ""), "meses": meses})
    return {"anio": anio, "nivel": nivel, "cuentas": filas}


def diario(empresa, desde, hasta, nivel=6, cuenta_desde="", cuenta_hasta=""):
    """Libro diario resumido: por mes y tipo de comprobante, débitos y créditos de cada cuenta."""
    nombres_clase = dict(Clase.choices)
    qs = (_base(empresa, "", cuenta_desde, cuenta_hasta).filter(comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta)
          .annotate(mes=TruncMonth("comprobante__fecha"))
          .values("mes", "comprobante__clase", "cuenta__codigo").annotate(d=Sum("debito"), c=Sum("credito")))
    grupos = defaultdict(lambda: defaultdict(lambda: [CERO, CERO]))
    for r in qs:
        m = r["mes"].date() if hasattr(r["mes"], "date") else r["mes"]
        k = (m, r["comprobante__clase"])
        c = r["cuenta__codigo"][:nivel]
        grupos[k][c][0] += r["d"] or CERO
        grupos[k][c][1] += r["c"] or CERO
    nombres = dict(CuentaPUC.objects.filter(empresa=empresa).values_list("codigo", "nombre"))
    bloques = []
    for (m, clase) in sorted(grupos):
        lineas = [{"cuenta": c, "nombre": nombres.get(c, ""), "debitos": d, "creditos": cr}
                  for c, (d, cr) in sorted(grupos[(m, clase)].items())]
        bloques.append({"mes": m.strftime("%Y-%m"), "mes_nombre": _mes(m), "clase": clase,
                        "clase_nombre": nombres_clase.get(clase, clase), "lineas": lineas,
                        "debitos": sum((x["debitos"] for x in lineas), CERO),
                        "creditos": sum((x["creditos"] for x in lineas), CERO)})
    return {"desde": desde, "hasta": hasta, "bloques": bloques}


# --------------------------------------------------------------------------- Excel
def excel(tipo, datos, empresa):
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    azul = PatternFill("solid", fgColor="1B4965")
    pesos = '#,##0.00;[Red]-#,##0.00'
    titulo = {"auxiliar": "Libro auxiliar", "mayor": "Libro mayor y balances", "diario": "Libro diario"}[tipo]
    ws.title = titulo[:30]
    ws.append([empresa.razon_social])
    ws.append([f"NIT {empresa.nit}-{empresa.dv}" if empresa.dv else f"NIT {empresa.nit}"])
    ws["A1"].font = Font(bold=True, size=13)

    def cabeza(cols):
        ws.append([])
        ws.append(cols)
        for c in ws[ws.max_row]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), azul

    if tipo == "auxiliar":
        ws.append([f"{titulo} de {datos['cuenta'] or 'todas las cuentas'} del {datos['desde']:%d/%m/%Y} al {datos['hasta']:%d/%m/%Y}"])
        cols = ["Cuenta", "Nombre"] + (["Mes"] if datos["agrupar"] != "tercero" else []) + (
            ["NIT", "Tercero"] if datos["agrupar"] != "mes" else []) + ["Saldo inicial", "Débitos", "Créditos", "Saldo final"]
        cabeza(cols)
        for f in datos["filas"]:
            ws.append([f["cuenta"], f["nombre_cuenta"]] + ([f["mes_nombre"]] if "mes" in f else []) + (
                [f["nit"], f["tercero"]] if "tercero" in f else []) +
                [float(f["saldo_inicial"]), float(f["debitos"]), float(f["creditos"]), float(f["saldo_final"])])
        ws.append([])
        ws.append(["Totales"] + [""] * (len(cols) - 4) + [float(datos["totales"]["debitos"]), float(datos["totales"]["creditos"])])
    elif tipo == "mayor":
        ws.append([f"{titulo} {datos['anio']}"])
        cabeza(["Cuenta", "Nombre", "Mes", "Saldo inicial", "Débitos", "Créditos", "Saldo final"])
        for c in datos["cuentas"]:
            for m in c["meses"]:
                ws.append([c["cuenta"], c["nombre"], m["mes_nombre"], float(m["saldo_inicial"]), float(m["debitos"]),
                           float(m["creditos"]), float(m["saldo_final"])])
    else:
        ws.append([f"{titulo} del {datos['desde']:%d/%m/%Y} al {datos['hasta']:%d/%m/%Y}"])
        cabeza(["Mes", "Comprobante", "Cuenta", "Nombre", "Débitos", "Créditos"])
        for b in datos["bloques"]:
            for x in b["lineas"]:
                ws.append([b["mes_nombre"], b["clase_nombre"], x["cuenta"], x["nombre"], float(x["debitos"]), float(x["creditos"])])
            ws.append(["", f"Total {b['clase_nombre']} {b['mes_nombre']}", "", "", float(b["debitos"]), float(b["creditos"])])
            ws[ws.max_row][1].font = Font(bold=True)
    for col in ws.iter_cols(min_row=5):
        for c in col:
            if isinstance(c.value, float):
                c.number_format = pesos
    for letra, ancho in zip("ABCDEFGHIJ", (12, 40, 14, 14, 36, 16, 16, 16, 16, 16)):
        ws.column_dimensions[letra].width = ancho
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def excel_balance(empresa, desde, hasta, nivel, filas, totales, por_tercero):
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Balance de prueba"
    ws.append([empresa.razon_social])
    ws.append([f"NIT {empresa.nit}-{empresa.dv}" if empresa.dv else f"NIT {empresa.nit}"])
    ws.append([f"Balance de prueba{' por terceros' if por_tercero else ''} del {desde:%d/%m/%Y} al {hasta:%d/%m/%Y}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([])
    cols = ["Cuenta", "Nombre"] + (["NIT", "Tercero"] if por_tercero else []) + ["Saldo anterior", "Débitos", "Créditos", "Saldo final"]
    ws.append(cols)
    for c in ws[ws.max_row]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1B4965")
    vacio = ["", ""] if por_tercero else []
    for f in filas:
        ws.append([f["codigo"], f["nombre"], *vacio, float(f["saldo_anterior"]), float(f["debitos"]), float(f["creditos"]),
                   float(f["saldo_final"])])
        for c in ws[ws.max_row][:2]:
            c.font = Font(bold=bool(por_tercero) or len(f["codigo"]) <= 2)
        for t in f.get("terceros", []):
            ws.append(["", "", t["nit"], t["nombre"], float(t["saldo_anterior"]), float(t["debitos"]), float(t["creditos"]),
                       float(t["saldo_final"])])
    ws.append([])
    ws.append(["Totales", "", *vacio, "", float(totales["debitos"]), float(totales["creditos"])])
    for fila in ws.iter_rows(min_row=6):
        for c in fila:
            if isinstance(c.value, float):
                c.number_format = '#,##0.00;[Red]-#,##0.00'
    for letra, ancho in zip("ABCDEFGH", (12, 40, 14, 36, 16, 16, 16, 16) if por_tercero else (12, 44, 16, 16, 16, 16)):
        ws.column_dimensions[letra].width = ancho
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
