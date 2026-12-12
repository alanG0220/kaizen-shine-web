"""
Informe gerencial en Excel, armado desde los libros (modelo: el informe que el contador entrega al gerente cada mes).

Hojas:
1. Estado de resultados comparativo mes a mes (clases 4 a 7 hasta auxiliar), total del año y % sobre ingresos.
2. Ventas por producto y rentabilidad (POS de Kaizen: unidades, venta neta, costo de receta, utilidad, margen).
3. Ventas por mes y por año (todos los años en libros), variación contra el año anterior, meta y cumplimiento.
4. Análisis de una cuenta por tercero, separando personas jurídicas y naturales (por defecto, transportes y fletes).
5. Indicadores financieros: balance al 31 de diciembre anterior y al corte, liquidez, endeudamiento, actividad,
   rentabilidad y crecimiento.
6. Inventario valorizado por producto (kárdex de Kaizen; sin kárdex, los saldos de la cuenta 14).
"""
import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO

from django.db.models import Sum
from django.db.models.functions import TruncMonth

from empresas.models import CuentaPUC

from .models import Movimiento

CERO = Decimal("0")
MESES = ["ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"]


def _movs(empresa):
    return Movimiento.objects.filter(comprobante__empresa=empresa).exclude(comprobante__clase="CIE")


def _signo(codigo):
    return 1 if codigo[:1] in ("1", "5", "6", "7") else -1


def _saldo(empresa, prefijos, corte, desde=None, excluir=()):
    qs = Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__fecha__lte=corte)
    if desde:
        qs = qs.filter(comprobante__fecha__gte=desde)
    total = CERO
    for p in prefijos:
        sub = qs.filter(cuenta__codigo__startswith=p)
        for e in excluir:
            sub = sub.exclude(cuenta__codigo__startswith=e)
        r = sub.aggregate(d=Sum("debito"), c=Sum("credito"))
        total += ((r["d"] or CERO) - (r["c"] or CERO)) * _signo(p)
    return total


def _resultado(empresa, prefijo, desde, hasta):
    """Saldo del periodo de una cuenta de resultados, positivo en su naturaleza (ingresos crédito, gastos débito)."""
    return _saldo(empresa, [prefijo], hasta, desde)


# --------------------------------------------------------------------------- 1. comparativo mensual
def comparativo(empresa, corte):
    desde = date(corte.year, 1, 1)
    nombres = dict(CuentaPUC.objects.filter(empresa=empresa).values_list("codigo", "nombre"))
    por_mes = defaultdict(lambda: [CERO] * 12)
    for r in (_movs(empresa).filter(comprobante__fecha__gte=desde, comprobante__fecha__lte=corte, cuenta__codigo__regex=r"^[4-7]")
              .annotate(mes=TruncMonth("comprobante__fecha")).values("cuenta__codigo", "mes").annotate(d=Sum("debito"), c=Sum("credito"))):
        cod = r["cuenta__codigo"]
        valor = ((r["d"] or CERO) - (r["c"] or CERO)) * _signo(cod)
        for nivel in (1, 2, 4, 6, len(cod)):
            if nivel <= len(cod):
                por_mes[cod[:nivel]][r["mes"].month - 1] += valor
    meses = corte.month
    ingresos = sum(por_mes.get("4", [CERO] * 12)[:meses], CERO)
    filas = []
    for cod in sorted(por_mes, key=lambda c: (c[:1], c)):
        valores = por_mes[cod][:meses]
        total = sum(valores, CERO)
        if not total and not any(valores):
            continue
        nivel = {1: 0, 2: 1, 4: 2, 6: 3}.get(len(cod), 3 if len(cod) > 6 and cod[:6] not in por_mes else 4)
        filas.append({"codigo": cod, "nombre": nombres.get(cod, cod), "nivel": nivel, "total": total,
                      "pct": (total / ingresos) if ingresos else None, "meses": valores})

    def suma(pref):
        return [sum((por_mes.get(p, [CERO] * 12)[m] for p in pref), CERO) for m in range(meses)]

    def resta(a, b):
        return [x - y for x, y in zip(a, b)]

    bruta = resta(suma(["41"]), suma(["6", "7"]))
    operacional = resta(bruta, suma(["51", "52"]))
    antes = resta([o + x for o, x in zip(operacional, suma(["42"]))], suma(["53"]))
    neta = resta(antes, suma(["54"]))
    utilidades = [("UTILIDAD BRUTA", bruta), ("UTILIDAD OPERACIONAL", operacional), ("UTILIDAD ANTES DE IMPUESTOS", antes),
                  ("UTILIDAD (PÉRDIDA) NETA", neta)]
    return {"meses": MESES[:meses], "filas": filas, "ingresos": ingresos,
            "utilidades": [{"nombre": n, "meses": v, "total": sum(v, CERO), "pct": (sum(v, CERO) / ingresos) if ingresos else None}
                           for n, v in utilidades]}


# --------------------------------------------------------------------------- 2. ventas por producto
def ventas_producto(empresa, corte):
    try:
        from inventario.informes_restaurante import ingenieria_menu

        d = ingenieria_menu(empresa, date(corte.year, 1, 1), corte)
    except Exception:  # noqa: BLE001 — sin POS ni recetas
        return []
    filas = []
    for p in d["platos"]:
        costo = (p["costo"] or CERO) * p["unidades"] if p.get("costo") is not None else CERO
        util = p["margen_total"] if p.get("margen_total") is not None else p["ventas"] - costo
        filas.append({"producto": p["item"], "grupo": p.get("categoria", ""), "unidades": p["unidades"], "venta": p["ventas"],
                      "precio": (p["ventas"] / p["unidades"]) if p["unidades"] else CERO, "costo": costo, "utilidad": util,
                      "margen": (util / p["ventas"]) if p["ventas"] else None})
    total_v = sum((f["venta"] for f in filas), CERO)
    total_u = sum((f["utilidad"] for f in filas), CERO)
    for f in filas:
        f["part_venta"] = (f["venta"] / total_v) if total_v else None
        f["part_util"] = (f["utilidad"] / total_u) if total_u else None
    return filas


# --------------------------------------------------------------------------- 3. ventas por mes y año
def ventas_anuales(empresa, corte, meta_pct=Decimal("12")):
    anios = defaultdict(lambda: [None] * 12)
    for r in (_movs(empresa).filter(cuenta__codigo__startswith="4", comprobante__fecha__lte=corte)
              .exclude(comprobante__clase="INI")
              .annotate(mes=TruncMonth("comprobante__fecha")).values("mes").annotate(d=Sum("debito"), c=Sum("credito"))):
        anios[r["mes"].year][r["mes"].month - 1] = (r["c"] or CERO) - (r["d"] or CERO)
    filas = []
    for a in sorted(anios):
        v = anios[a]
        reales = [x for x in v if x is not None]
        total = sum(reales, CERO)
        filas.append({"anio": a, "meses": v, "total": total, "promedio": (total / len(reales)) if reales else CERO,
                      "al_corte": sum((x or CERO for x in v[:corte.month]), CERO)})
    actual = anios.get(corte.year)
    anterior = anios.get(corte.year - 1)
    comparacion = None
    if actual and anterior:
        factor = 1 + meta_pct / 100
        comparacion = {
            "variacion_pct": [((x / y) - 1) if x is not None and y else None for x, y in zip(actual, anterior)],
            "variacion": [(x - y) if x is not None and y is not None else None for x, y in zip(actual, anterior)],
            "meta": [(y * factor) if y is not None else None for y in anterior],
            "cumplimiento": [(x / (y * factor)) if x is not None and y else None for x, y in zip(actual, anterior)],
            "meta_pct": meta_pct,
        }
    return {"filas": filas, "comparacion": comparacion, "anio": corte.year}


# --------------------------------------------------------------------------- 4. cuenta por tercero
def cuenta_por_tercero(empresa, corte, cuentas=None):
    if not cuentas:
        cuentas = list(CuentaPUC.objects.filter(empresa=empresa, codigo__regex=r"^[567]\d{5,}$", movimiento=True)
                       .filter(nombre__iregex=r"transporte|flete|acarreo").values_list("codigo", flat=True))
    if not cuentas:
        return None
    qs = (Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__fecha__gte=date(corte.year, 1, 1),
                                    comprobante__fecha__lte=corte, cuenta__codigo__in=cuentas)
          .values("tercero__nit", "tercero__nombre", "tercero__tipo_persona").annotate(d=Sum("debito"), c=Sum("credito")))
    juridicas, naturales = [], []
    for r in qs:
        valor = (r["d"] or CERO) - (r["c"] or CERO)
        if not valor:
            continue
        nit = r["tercero__nit"] or ""
        es_juridica = r["tercero__tipo_persona"] == "1" or (len(nit) == 9 and nit[:1] in "89")
        (juridicas if es_juridica else naturales).append({"nit": nit or "Sin tercero", "nombre": r["tercero__nombre"] or "Sin tercero",
                                                         "valor": valor})
    for g in (juridicas, naturales):
        g.sort(key=lambda x: -x["valor"])
    nombres = ", ".join(f"{c} {n}" for c, n in CuentaPUC.objects.filter(empresa=empresa, codigo__in=cuentas).values_list("codigo", "nombre"))
    return {"cuentas": nombres, "juridicas": juridicas, "naturales": naturales,
            "total": sum((x["valor"] for x in juridicas + naturales), CERO)}


# --------------------------------------------------------------------------- 5. indicadores
GRUPOS_BALANCE = [
    ("ACTIVO CORRIENTE", None),
    ("Efectivo y equivalentes", (["11"], ())),
    ("Inversiones", (["12"], ())),
    ("Clientes", (["1305"], ())),
    ("Otros deudores y anticipos", (["13"], ("1305",))),
    ("Inventarios", (["14"], ())),
    ("ACTIVO NO CORRIENTE", None),
    ("Propiedad, planta y equipo (neto)", (["15"], ())),
    ("Otros activos", (["16", "17", "18", "19"], ())),
    ("PASIVO", None),
    ("Obligaciones financieras", (["21"], ())),
    ("Proveedores", (["22"], ())),
    ("Cuentas por pagar y retenciones", (["23"], ())),
    ("Impuestos por pagar", (["24"], ())),
    ("Obligaciones laborales", (["25"], ())),
    ("Otros pasivos", (["26", "27", "28", "29"], ())),
    ("PATRIMONIO", None),
    ("Capital", (["31"], ())),
    ("Reservas", (["33"], ())),
    ("Resultados de ejercicios (36 y 37)", (["36", "37"], ())),
    ("Otro patrimonio", (["32", "34", "38"], ())),
]


def indicadores(empresa, corte):
    cierre = date(corte.year - 1, 12, 31)
    desde = date(corte.year, 1, 1)
    balance = []
    v = {}
    for nombre, regla in GRUPOS_BALANCE:
        if regla is None:
            balance.append({"nombre": nombre, "titulo": True})
            continue
        pref, excl = regla
        a, b = _saldo(empresa, pref, cierre, excluir=excl), _saldo(empresa, pref, corte, excluir=excl)
        v[nombre] = b
        balance.append({"nombre": nombre, "anterior": a, "actual": b, "variacion": b - a, "pct": ((b / a) - 1) if a else None})
    # resultado del año aún en las cuentas de resultado (sin cierre)
    ingresos = _resultado(empresa, "4", desde, corte)
    ventas = _resultado(empresa, "41", desde, corte)
    costo_merc = _resultado(empresa, "6135", desde, corte) or _resultado(empresa, "61", desde, corte)
    costo_total = _resultado(empresa, "6", desde, corte) + _resultado(empresa, "7", desde, corte)
    gastos_av = _resultado(empresa, "51", desde, corte) + _resultado(empresa, "52", desde, corte)
    utilidad = ingresos - costo_total - _resultado(empresa, "5", desde, corte)
    operacional = ventas - costo_total - gastos_av
    personal = _resultado(empresa, "5105", desde, corte) + _resultado(empresa, "5205", desde, corte)
    ac = sum((v[k] for k in ("Efectivo y equivalentes", "Inversiones", "Clientes", "Otros deudores y anticipos", "Inventarios")), CERO)
    activo = ac + v["Propiedad, planta y equipo (neto)"] + v["Otros activos"]
    pasivo = sum((v[k] for k in ("Obligaciones financieras", "Proveedores", "Cuentas por pagar y retenciones", "Impuestos por pagar",
                                 "Obligaciones laborales", "Otros pasivos")), CERO)
    patrimonio = activo - pasivo
    dias = (corte - desde).days + 1
    ventas_ant = _resultado(empresa, "41", date(corte.year - 1, 1, 1), date(corte.year - 1, corte.month,
                                                                          min(corte.day, calendar.monthrange(corte.year - 1, corte.month)[1])))

    def div(a, b):
        return (a / b) if b else None

    cartera = div(v["Clientes"] * dias, ventas)
    inventario = div(v["Inventarios"] * dias, costo_merc)
    proveedores = div(v["Proveedores"] * dias, costo_merc)
    ind = [
        ("LIQUIDEZ", None, None, None, None),
        ("Razón corriente", "Activo corriente / pasivo corriente", div(ac, pasivo), "veces", "Por cada $1 de deuda de corto plazo."),
        ("Prueba ácida", "(Activo corriente − inventarios) / pasivo corriente", div(ac - v["Inventarios"], pasivo), "veces",
         "Capacidad de pago sin vender inventario."),
        ("Capital de trabajo", "Activo corriente − pasivo corriente", ac - pasivo, "$", "Recursos propios para operar."),
        ("Efectivo / pasivo corriente", "(Efectivo + inversiones) / pasivo", div(v["Efectivo y equivalentes"] + v["Inversiones"], pasivo),
         "veces", "Cobertura inmediata de la deuda."),
        ("ENDEUDAMIENTO", None, None, None, None),
        ("Endeudamiento total", "Pasivo / activo", div(pasivo, activo), "%", "Activo financiado por terceros."),
        ("Autonomía", "Patrimonio / activo", div(patrimonio, activo), "%", "Activo financiado por los socios."),
        ("Apalancamiento", "Pasivo / patrimonio", div(pasivo, patrimonio), "veces", "Deuda por cada $1 de patrimonio."),
        ("Concentración en proveedores", "Proveedores / pasivo", div(v["Proveedores"], pasivo), "%", "Peso de los proveedores en la deuda."),
        ("ACTIVIDAD", None, None, None, None),
        ("Rotación de cartera", "Clientes / ventas netas × días", cartera, "días", "Días que tardan los clientes en pagar (incluye IVA)."),
        ("Rotación de inventario", "Inventario / costo de mercancía × días", inventario, "días", "Días de venta que cubre el inventario."),
        ("Rotación de proveedores", "Proveedores / costo de mercancía × días", proveedores, "días", "Días promedio de pago."),
        ("Ciclo de caja", "Cartera + inventario − proveedores",
         (cartera or 0) + (inventario or 0) - (proveedores or 0) if cartera is not None else None, "días", "Días que la empresa financia su operación."),
        ("RENTABILIDAD", None, None, None, None),
        ("Margen bruto", "(Ventas − costo de ventas) / ventas", div(ventas - costo_total, ventas), "%", "Con todo el costo de ventas."),
        ("Margen operacional", "Utilidad operacional / ventas", div(operacional, ventas), "%", "Antes de otros ingresos y gastos."),
        ("Margen neto", "Utilidad / ingresos totales", div(utilidad, ingresos), "%", "Lo que queda de cada $100."),
        ("ROA", "Utilidad del año / activo", div(utilidad, activo), "%", "Sin anualizar."),
        ("ROE", "Utilidad del año / patrimonio", div(utilidad, patrimonio), "%", "Sin anualizar."),
        ("CRECIMIENTO Y GASTO", None, None, None, None),
        ("Crecimiento de ventas", "Ventas del año / mismo periodo del año anterior − 1", div(ventas, ventas_ant) - 1 if ventas_ant else None,
         "%", "Contra el mismo periodo del año anterior."),
        ("Gasto de personal / ventas", "(5105 + 5205) / ventas", div(personal, ventas), "%", ""),
        ("Gastos de administración y ventas / ventas", "(51 + 52) / ventas", div(gastos_av, ventas), "%", ""),
    ]
    return {"cierre": cierre, "corte": corte, "balance": balance, "dias": dias,
            "totales": {"activo_corriente": ac, "activo": activo, "pasivo": pasivo, "patrimonio": patrimonio},
            "resultados": {"ingresos": ingresos, "ventas": ventas, "costo_mercancia": costo_merc, "costo_ventas": costo_total,
                           "gastos_adm_ventas": gastos_av, "utilidad": utilidad},
            "indicadores": [{"nombre": n, "formula": f, "valor": x, "unidad": u, "lectura": l, "titulo": f is None}
                            for n, f, x, u, l in ind]}


# --------------------------------------------------------------------------- 6. inventario valorizado
def inventario_valorizado(empresa, corte):
    from inventario.models import MovimientoInventario, ProductoEmpresa

    existencias = {r["producto_id"]: r["q"] for r in MovimientoInventario.objects.filter(empresa=empresa, fecha__date__lte=corte)
                   .values("producto_id").annotate(q=Sum("cantidad")) if r["q"]}
    filas = []
    for p in ProductoEmpresa.objects.filter(pk__in=existencias).select_related("producto__grupo"):
        q = existencias[p.pk]
        filas.append({"codigo": p.codigo_programa or p.producto.codigo, "producto": p.producto.nombre,
                      "categoria": p.producto.grupo.nombre if p.producto.grupo_id else "", "cantidad": q,
                      "costo": p.costo_promedio, "valor": q * p.costo_promedio})
    filas.sort(key=lambda f: -f["valor"])
    total = sum((f["valor"] for f in filas), CERO)
    for f in filas:
        f["part"] = (f["valor"] / total) if total else None
    contable = _saldo(empresa, ["14"], corte)
    return {"filas": filas, "total": total, "contable": contable}


# --------------------------------------------------------------------------- Excel
def excel(empresa, corte, meta_pct=Decimal("12"), cuentas=None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    PESOS, PCT, NUM = '#,##0;[Red]-#,##0', "0.0%", "#,##0.00"
    AZUL = PatternFill("solid", fgColor="1F3A5F")
    GRIS = PatternFill("solid", fgColor="E8EDF4")
    nit = f"NIT {empresa.nit}{('-' + empresa.dv) if empresa.dv else ''}"
    wb = Workbook()

    def hoja(titulo, subtitulo, detalle, primera=False):
        ws = wb.active if primera else wb.create_sheet()
        ws.title = titulo[:31]
        for i, t in enumerate((empresa.razon_social, nit, subtitulo, detalle), start=1):
            ws.cell(i, 1, t).font = Font(bold=i <= 3, size=13 if i == 1 else 11, italic=i == 4)
        return ws

    def encabezado(ws, fila, titulos):
        for j, t in enumerate(titulos, start=1):
            c = ws.cell(fila, j, t)
            c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), AZUL, Alignment(horizontal="center", wrap_text=True)

    def anchos(ws, valores):
        for j, a in enumerate(valores, start=1):
            ws.column_dimensions[get_column_letter(j)].width = a

    def poner(ws, fila, col, valor, formato=None, negrita=False):
        c = ws.cell(fila, col, float(valor) if isinstance(valor, Decimal) else valor)
        if formato and valor is not None:
            c.number_format = formato
        if negrita:
            c.font = Font(bold=True)
        return c

    mes = MESES[corte.month - 1].lower()
    # 1
    d = comparativo(empresa, corte)
    ws = hoja("1. Comparativo", f"ESTADO DE RESULTADOS COMPARATIVO MENSUAL {corte.year}",
              f"Enero a {mes} de {corte.year} · Cifras en pesos colombianos · Fuente: libros de Kaizen", primera=True)
    encabezado(ws, 6, ["Cód", "Cuenta", f"Total ene–{mes}", "% ingr.", *d["meses"]])
    f = 7
    for x in d["filas"]:
        negrita = x["nivel"] <= 1
        poner(ws, f, 1, int(x["codigo"]) if x["codigo"].isdigit() else x["codigo"], negrita=negrita)
        poner(ws, f, 2, "   " * x["nivel"] + x["nombre"], negrita=negrita)
        poner(ws, f, 3, x["total"], PESOS, negrita)
        poner(ws, f, 4, x["pct"], PCT)
        for j, m in enumerate(x["meses"]):
            poner(ws, f, 5 + j, m, PESOS, negrita)
        if x["nivel"] == 0:
            for j in range(1, 5 + len(d["meses"])):
                ws.cell(f, j).fill = GRIS
        f += 1
    f += 1
    for u in d["utilidades"]:
        poner(ws, f, 2, u["nombre"], negrita=True)
        poner(ws, f, 3, u["total"], PESOS, True)
        poner(ws, f, 4, u["pct"], PCT)
        for j, m in enumerate(u["meses"]):
            poner(ws, f, 5 + j, m, PESOS, True)
        f += 1
    anchos(ws, [11, 46, 16, 8] + [14] * len(d["meses"]))
    ws.freeze_panes = "C7"
    # 2
    filas = ventas_producto(empresa, corte)
    ws = hoja("2. Ventas por producto", f"VENTAS POR PRODUCTO Y RENTABILIDAD · ENERO A {mes.upper()} {corte.year}",
              "Ventas del punto de venta de Kaizen (netas de impuestos) · Costo según receta o costo promedio")
    encabezado(ws, 6, ["Producto", "Grupo", "Cantidad vendida", "Venta neta", "Precio prom. unitario", "Costo total", "Utilidad bruta",
                       "Margen %", "Participación ventas", "Participación utilidad"])
    if not filas:
        ws.cell(7, 1, "La empresa no registra ventas por producto en Kaizen (POS). Con facturación de otro programa, este "
                      "análisis se arma con el informe de ventas por producto de ese programa.")
    for i, x in enumerate(filas, start=7):
        for j, (k, fmt) in enumerate([("producto", None), ("grupo", None), ("unidades", NUM), ("venta", PESOS), ("precio", PESOS),
                                      ("costo", PESOS), ("utilidad", PESOS), ("margen", PCT), ("part_venta", PCT), ("part_util", PCT)], start=1):
            poner(ws, i, j, x[k], fmt)
    anchos(ws, [44, 20, 12, 15, 14, 15, 15, 10, 12, 12])
    # 3
    va = ventas_anuales(empresa, corte, meta_pct)
    ws = hoja("3. Ventas mes y año", "INFORME DE VENTAS POR MES Y POR AÑO", "Ingresos totales (clase 4) por mes según los libros de Kaizen")
    encabezado(ws, 6, ["Año", *MESES, "Total", "Promedio mes", f"Total ene–{mes}"])
    f = 7
    for x in va["filas"]:
        poner(ws, f, 1, x["anio"], negrita=True)
        for j, m in enumerate(x["meses"]):
            poner(ws, f, 2 + j, m, PESOS)
        poner(ws, f, 14, x["total"], PESOS, True)
        poner(ws, f, 15, x["promedio"], PESOS)
        poner(ws, f, 16, x["al_corte"], PESOS)
        f += 1
    c = va["comparacion"]
    if c:
        f += 1
        for nombre, clave, fmt in ((f"Var. {corte.year} vs {corte.year - 1}", "variacion_pct", PCT),
                                   (f"Var. $ {corte.year} vs {corte.year - 1}", "variacion", PESOS),
                                   (f"Meta {corte.year} (+{c['meta_pct']}% s/{corte.year - 1})", "meta", PESOS),
                                   ("Cumplimiento meta", "cumplimiento", PCT)):
            poner(ws, f, 1, nombre, negrita=True)
            for j, m in enumerate(c[clave]):
                poner(ws, f, 2 + j, m, fmt)
            f += 1
    anchos(ws, [30] + [13] * 15)
    # 4
    t = cuenta_por_tercero(empresa, corte, cuentas)
    ws = hoja("4. Cuenta por tercero", f"ANÁLISIS POR TERCERO · ENERO A {mes.upper()} {corte.year}",
              (t or {}).get("cuentas") or "Indique la cuenta a analizar (por defecto, transportes y fletes)")
    if t:
        f = 6
        for titulo, grupo in (("PERSONAS JURÍDICAS", t["juridicas"]), ("PERSONAS NATURALES", t["naturales"])):
            poner(ws, f, 1, titulo, negrita=True)
            encabezado(ws, f + 1, ["NIT / Cédula", "Tercero", f"Valor ene–{mes}", "% del grupo", "% del total"])
            sub = sum((x["valor"] for x in grupo), CERO)
            f += 2
            for x in grupo:
                poner(ws, f, 1, x["nit"])
                poner(ws, f, 2, x["nombre"])
                poner(ws, f, 3, x["valor"], PESOS)
                poner(ws, f, 4, (x["valor"] / sub) if sub else None, PCT)
                poner(ws, f, 5, (x["valor"] / t["total"]) if t["total"] else None, PCT)
                f += 1
            poner(ws, f, 2, f"Subtotal {titulo.lower()}", negrita=True)
            poner(ws, f, 3, sub, PESOS, True)
            poner(ws, f, 5, (sub / t["total"]) if t["total"] else None, PCT)
            f += 2
        poner(ws, f, 2, "TOTAL", negrita=True)
        poner(ws, f, 3, t["total"], PESOS, True)
    anchos(ws, [16, 50, 16, 12, 12])
    # 5
    ind = indicadores(empresa, corte)
    ws = hoja("5. Indicadores", f"INDICADORES FINANCIEROS · CORTE {corte:%d/%m/%Y}",
              f"Balance al {ind['cierre']:%d/%m/%Y} y al {corte:%d/%m/%Y}; resultados del año a la fecha")
    encabezado(ws, 6, ["Concepto", f"{ind['cierre']:%d-%m-%Y}", f"{corte:%d-%m-%Y}", "Variación $", "Variación %"])
    f = 7
    for x in ind["balance"]:
        if x.get("titulo"):
            poner(ws, f, 1, x["nombre"], negrita=True)
            ws.cell(f, 1).fill = GRIS
        else:
            poner(ws, f, 1, "   " + x["nombre"])
            for j, k, fmt in ((2, "anterior", PESOS), (3, "actual", PESOS), (4, "variacion", PESOS), (5, "pct", PCT)):
                poner(ws, f, j, x[k], fmt)
        f += 1
    f += 1
    for nombre, clave in (("TOTAL ACTIVO CORRIENTE", "activo_corriente"), ("TOTAL ACTIVO", "activo"), ("TOTAL PASIVO", "pasivo"),
                          ("TOTAL PATRIMONIO (activo − pasivo)", "patrimonio")):
        poner(ws, f, 1, nombre, negrita=True)
        poner(ws, f, 3, ind["totales"][clave], PESOS, True)
        f += 1
    f += 1
    encabezado(ws, f, ["Indicador", "Fórmula", "Resultado", "Unidad", "Lectura"])
    f += 1
    for x in ind["indicadores"]:
        if x["titulo"]:
            poner(ws, f, 1, x["nombre"], negrita=True)
            ws.cell(f, 1).fill = GRIS
        else:
            poner(ws, f, 1, "   " + x["nombre"])
            poner(ws, f, 2, x["formula"])
            poner(ws, f, 3, x["valor"], {"%": PCT, "$": PESOS}.get(x["unidad"], NUM))
            poner(ws, f, 4, x["unidad"])
            poner(ws, f, 5, x["lectura"])
        f += 1
    f += 1
    poner(ws, f, 1, "Notas: el patrimonio del corte incluye el resultado del año aún en cuentas de resultado. Los días de rotación usan "
                    f"{ind['dias']} días del año; la cartera incluye IVA.")
    anchos(ws, [40, 42, 18, 16, 50])
    # 6
    inv = inventario_valorizado(empresa, corte)
    ws = hoja("6. Inventario valorizado", f"INVENTARIO VALORIZADO AL {corte:%d/%m/%Y}", "Existencias del kárdex de Kaizen al costo promedio")
    encabezado(ws, 6, ["Código", "Producto", "Categoría", "Cantidad", "Costo unitario", "Valor total", "Participación"])
    f = 7
    for x in inv["filas"]:
        for j, (k, fmt) in enumerate([("codigo", None), ("producto", None), ("categoria", None), ("cantidad", NUM), ("costo", PESOS),
                                      ("valor", PESOS), ("part", PCT)], start=1):
            poner(ws, f, j, x[k], fmt)
        f += 1
    f += 1
    poner(ws, f, 2, "Total según kárdex", negrita=True)
    poner(ws, f, 6, inv["total"], PESOS, True)
    poner(ws, f + 1, 2, "Saldo contable de inventarios (14)", negrita=True)
    poner(ws, f + 1, 6, inv["contable"], PESOS, True)
    poner(ws, f + 2, 2, "Diferencia por conciliar", negrita=True)
    poner(ws, f + 2, 6, inv["contable"] - inv["total"], PESOS, True)
    anchos(ws, [12, 50, 20, 12, 14, 16, 12])
    salida = BytesIO()
    wb.save(salida)
    return salida.getvalue()
