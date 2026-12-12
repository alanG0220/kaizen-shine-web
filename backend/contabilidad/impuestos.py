"""
Liquidación de impuestos desde la contabilidad y conciliación acumulada de las declaraciones (control y auditoría).

Impuestos:
- fuente  · Formulario 350: retenciones practicadas por concepto (2365), retención de IVA (2367) y autorretenciones.
- iva     · Formulario 300: ingresos brutos, IVA generado (2408 sin el descontable), IVA descontable (240810) y
            retenciones de IVA que le practicaron (135517).
- inc     · Formulario 310: impuesto nacional al consumo generado (cuentas de impoconsumo de la 24).
- reteica · ReteICA Bogotá: retenciones de ICA practicadas (2368).
- ica     · ICA Bogotá: ingresos brutos netos × tarifa por mil, menos las retenciones de ICA que le practicaron (135518).
- simple  · Anticipo del régimen simple: ingresos brutos × tarifa del grupo.

Qué movimientos cuentan: solo los de comprobantes de operación (los que tocan ingresos, gastos, costos, activos,
clientes o proveedores). Así no se restan los pagos de la declaración anterior ni los cierres del impuesto, que solo
mueven la 24 contra bancos.

La conciliación compara, por periodo, lo que da la contabilidad con lo declarado en la tarea (valor pagado y número
de formulario) y muestra la diferencia y el acumulado del año.
"""
import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q, Sum

from .models import Comprobante, Movimiento

CERO = Decimal("0")
# Ojo: no incluir la 23 completa: la 2365 (retención) es 23 y su pago no es operación
OPERACION = ("4", "5", "6", "7", "14", "15", "16", "17", "1305", "22", "2335", "2380")

IMPUESTOS = {
    "fuente": {"nombre": "Retención en la fuente", "formulario": "350", "periodicidad": 1},
    "iva": {"nombre": "IVA", "formulario": "300", "periodicidad": 2},
    "inc": {"nombre": "Impuesto nacional al consumo", "formulario": "310", "periodicidad": 2},
    "reteica": {"nombre": "ReteICA Bogotá", "formulario": "ReteICA", "periodicidad": 2},
    "ica": {"nombre": "ICA Bogotá", "formulario": "ICA", "periodicidad": 2},
    "simple": {"nombre": "Anticipo régimen simple", "formulario": "2593", "periodicidad": 2},
    "icui": {"nombre": "Impuesto a comestibles ultraprocesados (ICUI)", "formulario": "340", "periodicidad": 2},
    "ibua": {"nombre": "Impuesto a bebidas ultraprocesadas azucaradas (IBUA)", "formulario": "335", "periodicidad": 2},
}
SALUDABLES = {"icui": ("249525", "ultraprocesad", "icui"), "ibua": ("249515", "azucarad", "ibua")}
# Nombre de la obligación en Tareas → impuesto
OBLIGACIONES = [("COMESTIBLES ULTRAPROCESADOS", "icui"), ("ULTRAPROCESADOS", "icui"), ("ICUI", "icui"), ("BEBIDAS", "ibua"),
                ("IBUA", "ibua"), ("RETENCION EN LA FUENTE", "fuente"), ("RETEICA", "reteica"), ("ICA", "ica"), ("ANTICIPO SIMPLE", "simple"),
                ("INC", "inc"), ("IVA", "iva")]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
MESES_LARGOS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
                "noviembre", "diciembre"]


def _sin_tildes(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "")) if unicodedata.category(c) != "Mn").upper()


def _fin_mes(a, m):
    return date(a + (m == 12), m % 12 + 1, 1) - timedelta(days=1)


def periodo(texto):
    """«Octubre 2026», «Bimestre 5 2026 (sep-oct)», «Cuatrimestre 3 2026», «Año gravable 2026» → (desde, hasta)."""
    t = _sin_tildes(texto)
    anio = re.search(r"(20\d\d)", t)
    if not anio:
        return None
    a = int(anio.group(1))
    for n, tam in (("BIMESTRE", 2), ("CUATRIMESTRE", 4), ("TRIMESTRE", 3), ("SEMESTRE", 6)):
        m = re.search(rf"\b{n}\s+(\d)", t)
        if m:
            k = int(m.group(1))
            ini = (k - 1) * tam + 1
            return date(a, ini, 1), _fin_mes(a, ini + tam - 1)
    if "ANO GRAVABLE" in t or "ANUAL" in t:
        return date(a, 1, 1), date(a, 12, 31)
    for i, mes in enumerate(MESES_LARGOS, 1):
        if _sin_tildes(mes) in t:
            return date(a, i, 1), _fin_mes(a, i)
    return None


def impuesto_de(nombre_obligacion):
    n = _sin_tildes(nombre_obligacion)
    for clave, imp in OBLIGACIONES:
        if re.search(rf"\b{clave}\b", n):
            return imp
    return None


def periodos(impuesto, anio, hasta=None):
    meses = IMPUESTOS[impuesto]["periodicidad"]
    hoy = hasta or date.today()
    salida = []
    for ini in range(1, 13, meses):
        d, h = date(anio, ini, 1), _fin_mes(anio, ini + meses - 1)
        if d > hoy:
            break
        nombre = MESES_LARGOS[ini - 1].capitalize() if meses == 1 else f"{MESES[ini - 1]}-{MESES[ini + meses - 2]}"
        salida.append((d, h, f"{nombre} {anio}"))
    return salida


def _base(empresa, desde, hasta):
    operacion = Q()
    for p in OPERACION:
        operacion |= Q(cuenta__codigo__startswith=p)
    de_operacion = Movimiento.objects.filter(operacion, comprobante=OuterRef("comprobante"))
    return (Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__estado=Comprobante.Estado.CONTABILIZADO,
                                      comprobante__fecha__range=(desde, hasta))
            .exclude(comprobante__clase="CIE").filter(Exists(de_operacion)))


def _saldo(qs, credito=True):
    r = qs.aggregate(d=Sum("debito"), c=Sum("credito"))
    d, c = r["d"] or CERO, r["c"] or CERO
    return c - d if credito else d - c


def _ingresos(base):
    return _saldo(base.filter(cuenta__codigo__startswith="41").exclude(cuenta__codigo__startswith="4175")), \
        _saldo(base.filter(cuenta__codigo__startswith="4175"), credito=False)


def _cuentas_inc(empresa):
    from empresas.models import CuentaPUC

    return list(CuentaPUC.objects.filter(empresa=empresa, codigo__startswith="24").filter(
        Q(codigo__startswith="240825") | Q(nombre__icontains="consumo") | Q(nombre__icontains="INC ")).values_list("id", flat=True))


def _tarifa_ica(empresa, fecha):
    """Tarifa por mil de la actividad principal del RUT en la tabla de Bogotá validada (si la hay)."""
    from tributario.models import Municipio, TarifaICA
    from tributario.servicios import SinTablaVigente, tabla_vigente

    ciiu = str((empresa.datos_rut or {}).get("ciiu_principal") or "").strip()
    bogota = Municipio.objects.filter(codigo_dane="11001").first()
    if not ciiu or bogota is None:
        return None
    try:
        tabla = tabla_vigente(fecha, bogota)
    except SinTablaVigente:
        return None
    t = TarifaICA.objects.filter(tabla=tabla, codigo_actividad__startswith=ciiu).first()
    return t.tarifa_por_mil if t else None


# Grupos de actividad del formulario 2593 (casillas 26 a 33, «en todo el país»)
GRUPOS_SIMPLE = {
    1: ("26", "Tiendas pequeñas, minimercados, micromercados y peluquería"),
    2: ("28", "Comercio, industria, servicios técnicos y mecánicos y demás actividades"),
    3: ("30", "Expendio de comidas y bebidas, y transporte"),
    4: ("32", "Servicios profesionales, de consultoría y científicos; educación y salud"),
}
# Sugerencia por cuenta del PUC (4 dígitos); el contador la corrige en la liquidación y queda guardada.
GRUPO_POR_CUENTA = {"4140": 3, "4145": 3, "4160": 4, "4165": 4}
# Aportes a pensión a cargo del empleador: subcuenta 70 de las cuentas de nómina (5105, 5205, 7205, 7305…)
PENSION_EMPLEADOR = r"^[57][0-9]0570"


def grupo_simple(empresa, cuenta4):
    try:
        return int((empresa.grupos_simple or {}).get(cuenta4) or GRUPO_POR_CUENTA.get(cuenta4) or 2)
    except (TypeError, ValueError):
        return 2


def _simple(empresa, b, desde, hasta, tarifa):
    """Anticipo bimestral SIMPLE con las casillas del formulario 2593 (página 1 y el total de ICA)."""
    from empresas.models import CuentaPUC

    nombres = {c.codigo: c.nombre for c in CuentaPUC.objects.filter(empresa=empresa, codigo__regex=r"^41\d\d$")}
    por_cuenta = {}
    for m in b.filter(cuenta__codigo__startswith="41").exclude(cuenta__codigo__startswith="4175").select_related("cuenta"):
        c4 = m.cuenta.codigo[:4]
        por_cuenta[c4] = por_cuenta.get(c4, CERO) + m.credito - m.debito
    devol = _saldo(b.filter(cuenta__codigo__startswith="4175"), credito=False)
    por_grupo = {g: CERO for g in GRUPOS_SIMPLE}
    cuentas = []
    for c4 in sorted(por_cuenta):
        g = grupo_simple(empresa, c4)
        por_grupo[g] = por_grupo.get(g, CERO) + por_cuenta[c4]
        cuentas.append({"cuenta": c4, "nombre": nombres.get(c4, c4), "valor": por_cuenta[c4], "grupo": g})
    casillas, notas = [], []
    for g, (cas, nombre) in GRUPOS_SIMPLE.items():
        if por_grupo[g]:
            casillas.append((cas, f"Ingresos brutos grupo {g}: {nombre}", por_grupo[g]))
    con_ingresos = [g for g, v in por_grupo.items() if v]
    if len(con_ingresos) > 1:
        notas.append("Tiene ingresos de varios grupos: la DIAN aplica a todos la tarifa consolidada más alta "
                     "(art. 908 par. 5 E.T.). Use esa tarifa.")
    brutos = sum(por_grupo.values(), CERO)
    if devol:
        notas.append(f"Las devoluciones en ventas ({devol:,.0f}) se restaron de los ingresos brutos (casilla 38).".replace(",", "."))
    c38 = brutos - devol
    casillas += [("38", "Ingresos brutos bimestrales", c38), ("39", "Ingresos no constitutivos de renta", CERO),
                 ("40", "Total ingresos netos bimestrales", c38)]
    pension = _saldo(b.filter(cuenta__codigo__regex=PENSION_EMPLEADOR), credito=False)
    inc_ids = _cuentas_inc(empresa)
    inc = _saldo(b.filter(cuenta_id__in=inc_ids)) if inc_ids else CERO
    if tarifa is None:
        notas.append("Falta la tarifa SIMPLE consolidada (casilla 34): indique el porcentaje del grupo y el rango de ingresos.")
        if pension:
            casillas.append(("44", "Aportes a pensión a cargo del empleador del bimestre", pension))
        total = None
    else:
        tarifa = Decimal(str(tarifa))
        c41 = (c38 * tarifa / 100).quantize(Decimal("1"))
        tica = _tarifa_ica(empresa, hasta)
        c42 = (c38 * tica / 1000).quantize(Decimal("1")) if tica else CERO
        if not tica:
            notas.append("Sin tarifa de ICA validada para la actividad principal: el ICA consolidado (casilla 42) va en cero; "
                         "complételo con la tarifa del municipio.")
        c43 = c41 - c42
        c46 = min(pension, max(c43, CERO))
        c48 = c43 - c46
        casillas += [("34", f"Tarifa SIMPLE consolidada ({tarifa} %)", None), ("41", "Anticipo SIMPLE (40 × 34)", c41),
                     ("42", f"ICA consolidado del bimestre{f' ({tica} por mil)' if tica else ''}", c42),
                     ("43", "Valor del anticipo componente SIMPLE nacional (41 − 42)", c43),
                     ("44", "Aportes a pensión a cargo del empleador del bimestre", pension),
                     ("46", "Aportes tomados como descuento", c46)]
        if pension - c46:
            casillas.append(("47", "Exceso de aportes (se lleva al bimestre siguiente)", pension - c46))
        casillas.append(("48", "Anticipo neto impuesto unificado SIMPLE (43 − 46)", c48))
        if inc:
            casillas += [("55", "Ingresos gravados con impuesto al consumo de comidas y bebidas", por_grupo[3]),
                         ("56", "Impuesto nacional al consumo (según libros)", inc)]
        casillas += [("69", "Valor a pagar: ICA", c42), ("70", "Valor a pagar: anticipo SIMPLE", c48)]
        if inc:
            casillas.append(("71", "Valor a pagar: impuesto al consumo", inc))
        total = c42 + c48 + inc
        if pension:
            notas.append("El descuento por pensión procede solo si los aportes se pagaron antes de presentar el recibo "
                         "(art. 903 par. 4 E.T.). Verifique la planilla.")
    if not pension:
        notas.append("No hay aportes a pensión del empleador en el bimestre (subcuentas 0570 de nómina).")
    return casillas, cuentas, notas, total


def liquidar(empresa, impuesto, desde, hasta, tarifa=None):
    """Devuelve {renglones: [(nombre, valor)], a_pagar, notas}. tarifa: por mil (ICA) o porcentaje (SIMPLE)."""
    from empresas.models import CuentaPUC

    b = _base(empresa, desde, hasta)
    r, notas = [], []
    if impuesto == "fuente":
        nombres = {c.codigo: c.nombre for c in CuentaPUC.objects.filter(empresa=empresa, codigo__regex=r"^2365\d\d$")}
        por = {}
        for m in b.filter(cuenta__codigo__startswith="2365").select_related("cuenta"):
            sub = m.cuenta.codigo[:6]
            por[sub] = por.get(sub, CERO) + m.credito - m.debito
        for sub in sorted(por):
            if por[sub] and sub != "236575":
                r.append((f"Retención · {nombres.get(sub, sub)}", por[sub]))
        if por.get("236575"):
            r.append(("Autorretenciones", por["236575"]))
        r.append(("Retención de IVA", _saldo(b.filter(cuenta__codigo__startswith="2367"))))
        total = sum((v for _, v in r), CERO)
    elif impuesto == "iva":
        brutos, devol = _ingresos(b)
        generado = _saldo(b.filter(cuenta__codigo__startswith="2408").exclude(cuenta__codigo__startswith="240810"))
        descontable = _saldo(b.filter(cuenta__codigo__startswith="240810"), credito=False)
        retenido = _saldo(b.filter(cuenta__codigo__startswith="135517"), credito=False)
        r = [("Ingresos brutos", brutos), ("Devoluciones en ventas", devol), ("IVA generado", generado),
             ("IVA descontable", descontable), ("Retenciones de IVA que le practicaron", retenido)]
        total = generado - descontable - retenido
        if total < 0:
            notas.append("Saldo a favor: se lleva a la declaración del siguiente periodo o se solicita en devolución.")
    elif impuesto == "inc":
        cuentas = _cuentas_inc(empresa)
        r = [("Impuesto al consumo generado", _saldo(b.filter(cuenta_id__in=cuentas)))]
        total = r[0][1]
    elif impuesto in SALUDABLES:
        codigo, palabra, sigla = SALUDABLES[impuesto]
        cuentas = list(CuentaPUC.objects.filter(empresa=empresa, codigo__startswith="24").filter(
            Q(codigo__startswith=codigo) | Q(nombre__icontains=palabra) | Q(nombre__icontains=sigla)).values_list("id", flat=True))
        r = [("Impuesto generado en las ventas", _saldo(b.filter(cuenta_id__in=cuentas)))]
        total = r[0][1]
        notas.append("Lo declaran el productor o el importador (no quien revende al consumidor final).")
    elif impuesto == "reteica":
        r = [("Retenciones de ICA practicadas", _saldo(b.filter(cuenta__codigo__startswith="2368")))]
        total = r[0][1]
    elif impuesto == "simple":
        casillas, cuentas, notas, total = _simple(empresa, b, desde, hasta, tarifa)
        r = [((f"{c}. " if c else "") + n, v) for c, n, v in casillas]
    elif impuesto == "ica":
        brutos, devol = _ingresos(b)
        netos = brutos - devol
        if tarifa is None and impuesto == "ica":
            tarifa = _tarifa_ica(empresa, hasta)
        r = [("Ingresos brutos", brutos), ("Devoluciones", devol), ("Ingresos netos gravables", netos)]
        if tarifa is None:
            notas.append("Falta la tarifa: la de la actividad principal del RUT en la tabla de Bogotá validada, o indíquela.")
            total = None
        else:
            tarifa = Decimal(str(tarifa))
            imp = (netos * tarifa / 1000).quantize(Decimal("1"))
            r.append((f"Impuesto ({tarifa} por mil)", imp))
            descuento = _saldo(b.filter(cuenta__codigo__startswith="135518"), credito=False)
            if descuento:
                r.append(("Retenciones de ICA que le practicaron", descuento))
            total = imp - descuento
    else:
        raise ValueError("Impuesto no reconocido.")
    redondo = None if total is None else (total / 1000).quantize(Decimal("1")) * 1000  # las declaraciones van a miles
    return {"impuesto": impuesto, "nombre": IMPUESTOS[impuesto]["nombre"], "formulario": IMPUESTOS[impuesto]["formulario"],
            "desde": desde, "hasta": hasta, "renglones": [{"nombre": n, "valor": v} for n, v in r],
            "total": total, "a_pagar": redondo, "notas": notas,
            **({"cuentas_simple": cuentas, "grupos_simple": {g: n for g, (_, n) in GRUPOS_SIMPLE.items()}} if impuesto == "simple" else {})}


def conciliacion(empresa, anio, tarifas=None):
    """
    Por impuesto y periodo del año: según libros, declarado y pagado (tarea), diferencia y estado; más el acumulado.
    Los periodos salen de las tareas de la empresa; si un impuesto tiene movimiento y no tiene tareas, de su periodicidad.
    """
    from tareas.models import Tarea

    tarifas = tarifas or {}
    hoy = date.today()
    filas = {}
    for t in Tarea.objects.filter(empresa=empresa).select_related("obligacion"):
        imp = impuesto_de(t.obligacion.nombre if t.obligacion_id else "")
        rango = periodo(t.periodo)
        if not imp or not rango or rango[0].year != anio:
            continue
        filas[(imp, rango)] = {"tarea": t, "periodo": t.periodo}
    for imp in ("fuente", "iva", "inc", "reteica", "icui", "ibua"):
        if any(k[0] == imp for k in filas):
            continue
        for d, h, nombre in periodos(imp, anio, hoy):
            liq = liquidar(empresa, imp, d, h)
            if liq["total"]:
                filas.setdefault((imp, (d, h)), {"tarea": None, "periodo": nombre})
    salida, resumen = [], {}
    for (imp, (d, h)), x in sorted(filas.items(), key=lambda k: (list(IMPUESTOS).index(k[0][0]), k[0][1][0])):
        liq = liquidar(empresa, imp, d, h, tarifas.get(imp))
        t = x["tarea"]
        declarado = t.valor_pagado if t and t.valor_pagado is not None else None
        libros = liq["a_pagar"]
        diferencia = (declarado - libros) if declarado is not None and libros is not None else None
        vencida = bool(t and t.fecha_limite and t.fecha_limite < hoy and t.estado not in Tarea.CIERRAN)
        if t and t.estado == Tarea.Estado.NO_APLICA:
            estado = "No aplica"
        elif declarado is None:
            estado = "Vencida sin declarar" if vencida else ("Sin tarea" if t is None else "Pendiente de declarar")
        elif diferencia is not None and abs(diferencia) > 1000:
            estado = "Diferencia con libros"
        else:
            estado = "Conciliada"
        fila = {"impuesto": imp, "nombre": IMPUESTOS[imp]["nombre"], "formulario": IMPUESTOS[imp]["formulario"], "periodo": x["periodo"],
                "desde": d, "hasta": h, "libros": libros, "declarado": declarado, "diferencia": diferencia, "estado": estado,
                "numero_formulario": t.numero_formulario if t else "", "presentada": t.fecha_presentacion if t else None,
                "vence": t.fecha_limite if t else None, "tarea_id": t.id if t else None, "notas": liq["notas"]}
        salida.append(fila)
        a = resumen.setdefault(imp, {"impuesto": imp, "nombre": IMPUESTOS[imp]["nombre"], "libros": CERO, "declarado": CERO,
                                     "periodos": 0, "conciliados": 0, "alertas": 0})
        a["periodos"] += 1
        a["libros"] += libros or CERO
        a["declarado"] += declarado or CERO
        a["conciliados"] += estado in ("Conciliada", "No aplica")
        a["alertas"] += estado in ("Diferencia con libros", "Vencida sin declarar")
    for a in resumen.values():
        a["diferencia"] = a["declarado"] - a["libros"]
    return {"anio": anio, "filas": salida, "resumen": list(resumen.values())}
