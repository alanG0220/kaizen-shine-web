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
    "simple_anual": {"nombre": "Declaración anual consolidada régimen simple", "formulario": "260", "periodicidad": 12},
    "icui": {"nombre": "Impuesto a comestibles ultraprocesados (ICUI)", "formulario": "340", "periodicidad": 2},
    "ibua": {"nombre": "Impuesto a bebidas ultraprocesadas azucaradas (IBUA)", "formulario": "335", "periodicidad": 2},
}
SALUDABLES = {"icui": ("249525", "ultraprocesad", "icui"), "ibua": ("249515", "azucarad", "ibua")}
# Nombre de la obligación en Tareas → impuesto
OBLIGACIONES = [("COMESTIBLES ULTRAPROCESADOS", "icui"), ("ULTRAPROCESADOS", "icui"), ("ICUI", "icui"), ("BEBIDAS", "ibua"),
                ("IBUA", "ibua"), ("RETENCION EN LA FUENTE", "fuente"), ("RETEICA", "reteica"), ("ICA", "ica"), ("ANTICIPO SIMPLE", "simple"), ("RECIBO ELECTRONICO SIMPLE", "simple"), ("SIMPLE", "simple_anual"),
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


# Grupos de actividad del SIMPLE (art. 908 E.T.) y sus casillas «en todo el país»: (formulario 2593, formulario 260).
# El grupo 4 agrupa educación, salud y servicios profesionales: la sentencia C-540 de 2023 revivió para ellos la tabla
# de la Ley 2155 de 2021.
GRUPOS_SIMPLE = {
    1: ("26", "Tiendas pequeñas, minimercados, micromercados y peluquería"),
    2: ("28", "Comercio, industria, servicios técnicos y mecánicos y demás actividades"),
    3: ("30", "Expendio de comidas y bebidas, y transporte"),
    4: ("32", "Servicios profesionales, de consultoría y científicos; educación y salud"),
}
CASILLA_260 = {1: "31", 2: "33", 3: "35", 4: "39"}
# Tarifa SIMPLE consolidada (%) por grupo: [(límite superior en UVT, tarifa)]. Anual con 6.000/15.000/30.000/100.000 UVT;
# bimestral (parágrafo 4) con 1.000/2.500/5.000/16.666 UVT.
_TARIFAS = {1: ("1.2", "2.8", "4.4", "5.6"), 2: ("1.6", "2.0", "3.5", "4.5"), 3: ("3.1", "3.4", "4.0", "4.5"),
            4: ("5.9", "7.3", "12", "14.5")}
_TOPES = {"anual": (6000, 15000, 30000, 100000), "bimestral": (1000, 2500, 5000, 16666)}
INC_SIMPLE = Decimal("8")  # impuesto al consumo de comidas y bebidas dentro del SIMPLE (art. 908 par. 1)
# Sugerencia por cuenta del PUC (4 dígitos); el contador la corrige en la liquidación y queda guardada.
GRUPO_POR_CUENTA = {"4140": 3, "4145": 3, "4160": 4, "4165": 4}
# Aportes a pensión a cargo del empleador: subcuenta 70 de las cuentas de nómina (5105, 5205, 7205, 7305…)
PENSION_EMPLEADOR = r"^[57][0-9]0570"


def grupo_simple(empresa, cuenta4):
    try:
        return int((empresa.grupos_simple or {}).get(cuenta4) or GRUPO_POR_CUENTA.get(cuenta4) or 2)
    except (TypeError, ValueError):
        return 2


def tarifa_simple(grupos, ingresos, uvt, periodo="bimestral"):
    """Tarifa consolidada del rango de ingresos; con varios grupos, la más alta (art. 908 par. 5). None si supera el tope."""
    en_uvt = ingresos / uvt if uvt else CERO
    mejor = None
    for g in grupos:
        for tope, tarifa in zip(_TOPES[periodo], _TARIFAS[g]):
            if en_uvt < tope:
                mejor = max(mejor or CERO, Decimal(tarifa))
                break
        else:
            return None
    return mejor


def _ingresos_simple(empresa, b):
    from empresas.models import CuentaPUC

    nombres = {c.codigo: c.nombre for c in CuentaPUC.objects.filter(empresa=empresa, codigo__regex=r"^41\d\d$")}
    por_cuenta = {}
    for m in b.filter(cuenta__codigo__startswith="41").exclude(cuenta__codigo__startswith="4175").select_related("cuenta"):
        c4 = m.cuenta.codigo[:4]
        por_cuenta[c4] = por_cuenta.get(c4, CERO) + m.credito - m.debito
    por_grupo = {g: CERO for g in GRUPOS_SIMPLE}
    cuentas = []
    for c4 in sorted(por_cuenta):
        g = grupo_simple(empresa, c4)
        por_grupo[g] += por_cuenta[c4]
        cuentas.append({"cuenta": c4, "nombre": nombres.get(c4, c4), "valor": por_cuenta[c4], "grupo": g})
    devol = _saldo(b.filter(cuenta__codigo__startswith="4175"), credito=False)
    return por_grupo, devol, cuentas


def _uvt(anio):
    from contabilidad.auditoria import _uvt as uvt

    return uvt(anio)


def _simple(empresa, b, desde, hasta, tarifa):
    """Anticipo bimestral SIMPLE con las casillas del formulario 2593 vigente (Resolución DIAN 81 de 2024)."""
    por_grupo, devol, cuentas = _ingresos_simple(empresa, b)
    casillas, notas = [], []
    for g, (cas, nombre) in GRUPOS_SIMPLE.items():
        if por_grupo[g]:
            casillas.append((cas, f"Ingresos brutos grupo {g}: {nombre}", por_grupo[g]))
    con_ingresos = [g for g, v in por_grupo.items() if v]
    brutos = sum(por_grupo.values(), CERO)
    if devol:
        notas.append(f"Las devoluciones en ventas ({devol:,.0f}) se restaron de los ingresos brutos (casilla 39).".replace(",", "."))
    c39 = brutos - devol
    c41 = c39
    casillas += [("39", "Ingresos brutos bimestrales", c39), ("40", "Ingresos no constitutivos de renta", CERO),
                 ("41", "Total ingresos netos bimestrales (39 − 40)", c41)]
    pension = _saldo(b.filter(cuenta__codigo__regex=PENSION_EMPLEADOR), credito=False)
    sugerida = tarifa_simple(con_ingresos or [2], c39, _uvt(hasta.year), "bimestral")
    if tarifa is None and sugerida is not None:
        tarifa = sugerida
        notas.append(f"Tarifa {sugerida} % tomada de la tabla bimestral del art. 908 par. 4 según el grupo y los ingresos "
                     "del bimestre en UVT. Puede escribir otra.")
    if len(con_ingresos) > 1:
        notas.append("Tiene ingresos de varios grupos: se aplica a todos la tarifa consolidada más alta (art. 908 par. 5 E.T.).")
    total = None
    if tarifa is None:
        notas.append("Los ingresos superan los topes del SIMPLE o falta la tarifa consolidada (casilla 36): indíquela.")
        if pension:
            casillas.append(("45", "Aportes a pensión a cargo del empleador, pagados en el bimestre", pension))
    else:
        tarifa = Decimal(str(tarifa))
        c42 = (c41 * tarifa / 100).quantize(Decimal("1"))
        tica = _tarifa_ica(empresa, hasta)
        c43 = (c41 * tica / 1000).quantize(Decimal("1")) if tica else CERO
        if not tica:
            notas.append("Sin tarifa de ICA validada para la actividad principal: el ICA consolidado (casilla 43) va en cero; "
                         "complételo con la tarifa del municipio.")
        c44 = max(c42 - c43, CERO)
        c47 = min(pension, c44)
        c49 = c44 - c47
        casillas += [("36", f"Tarifa SIMPLE consolidada ({tarifa} %)", None), ("42", "Anticipo SIMPLE (36 × 41)", c42),
                     ("43", f"ICA consolidado liquidado en el bimestre{f' ({tica} por mil)' if tica else ''}", c43),
                     ("44", "Valor anticipo componente SIMPLE nacional (42 − 43)", c44),
                     ("45", "Aportes a pensión a cargo del empleador, pagados en el bimestre", pension),
                     ("47", "Aportes tomados como descuento (limitados a la 44)", c47)]
        if pension - c47:
            casillas.append(("48", "Exceso de aportes (pasa al bimestre siguiente, casilla 46)", pension - c47))
        casillas.append(("49", "Anticipo neto impuesto unificado SIMPLE (44 − 47)", c49))
        inc = CERO
        if por_grupo[3] and _cuentas_inc(empresa):
            inc = (por_grupo[3] * INC_SIMPLE / 100).quantize(Decimal("1"))
            libros = _saldo(b.filter(cuenta_id__in=_cuentas_inc(empresa)))
            casillas += [("58", "Ingresos brutos gravados con impuesto al consumo", por_grupo[3]),
                         ("59", "Impuesto nacional al consumo (58 × 8 %)", inc)]
            if abs(libros - inc) > 1000:
                notas.append(f"El impuesto al consumo en libros ({libros:,.0f}) no coincide con el 8 % de la casilla 58: "
                             "revise la causación.".replace(",", "."))
        casillas += [("", "Total a pagar ICA", c43), ("", "Total a pagar anticipo SIMPLE", c49)]
        if inc:
            casillas.append(("", "Total a pagar impuesto al consumo", inc))
        total = c43 + c49 + inc
        if pension:
            notas.append("El descuento por pensión procede solo si los aportes se pagaron antes de presentar el recibo "
                         "(art. 903 par. 4 E.T.). Verifique la planilla. Si el bimestre anterior dejó exceso, súmelo en la casilla 46.")
    if not pension:
        notas.append("No hay aportes a pensión del empleador en el bimestre (subcuentas 0570 de nómina).")
    return casillas, cuentas, notas, total


def _simple_anual(empresa, b, desde, hasta, tarifa):
    """Declaración anual consolidada del SIMPLE: casillas del formulario 260 (año gravable 2024 y siguientes)."""
    anio = hasta.year
    por_grupo, devol, cuentas = _ingresos_simple(empresa, b)
    casillas, notas = [], []
    for g, cas in CASILLA_260.items():
        if por_grupo[g]:
            casillas.append((cas, f"Ingresos brutos anuales en todo el país, grupo {g}: {GRUPOS_SIMPLE[g][1]}", por_grupo[g]))
    con_ingresos = [g for g, v in por_grupo.items() if v]
    c43 = sum(por_grupo.values(), CERO) - devol
    if devol:
        notas.append(f"Las devoluciones en ventas ({devol:,.0f}) se restaron de los ingresos brutos (casilla 43).".replace(",", "."))
    c45 = c43
    casillas += [("43", "Total ingresos brutos sin ganancias ocasionales", c43), ("44", "Ingresos no constitutivos de renta", CERO),
                 ("45", "Total ingresos gravables (43 − 44)", c45)]
    uvt = _uvt(anio)
    sugerida = tarifa_simple(con_ingresos or [2], c45, uvt, "anual")
    if tarifa is None:
        tarifa = sugerida
        if sugerida is not None:
            notas.append(f"Tarifa {sugerida} % de la tabla anual del art. 908 E.T. ({c45 / uvt:,.0f} UVT de ingresos; "
                         f"UVT {uvt:,.0f}).".replace(",", "."))
    if len(con_ingresos) > 1:
        notas.append("Tiene ingresos de varios grupos: se aplica a todos la tarifa consolidada más alta (art. 908 par. 5 E.T.).")
    pension = _saldo(b.filter(cuenta__codigo__regex=PENSION_EMPLEADOR), credito=False)
    if tarifa is None:
        notas.append("Los ingresos superan 100.000 UVT (tope del SIMPLE) o falta la tarifa: indíquela.")
        return casillas + [("49", "Aportes a pensión a cargo del empleador", pension)], cuentas, notas, None
    tarifa = Decimal(str(tarifa))
    c46 = (c45 * tarifa / 100).quantize(Decimal("1"))
    tica = _tarifa_ica(empresa, hasta)
    c47 = (c45 * tica / 1000).quantize(Decimal("1")) if tica else CERO
    if not tica:
        notas.append("Sin tarifa de ICA validada: el componente ICA territorial (casilla 47) va en cero. En el formulario sale "
                     "de los recibos bimestrales presentados (casilla 95 del 2593) o de la hoja 2.")
    c48 = max(c46 - c47, CERO)
    gmf_cuentas = [c for c in _cuentas_gmf(empresa)]
    c51 = _saldo(b.filter(cuenta_id__in=gmf_cuentas), credito=False) if gmf_cuentas else CERO
    c52 = min(pension + c51, c48)
    c53 = c48 - c52
    # Anticipos: el anticipo neto de cada bimestre según libros (la DIAN los trae de los recibos 2593 presentados)
    c56, bimestres = CERO, []
    for n in range(6):
        d = date(anio, 2 * n + 1, 1)
        h = date(anio, 2 * n + 3, 1) - timedelta(days=1) if n < 5 else date(anio, 12, 31)
        if d > hasta:
            break
        cas_b, _, _, tot_b = _simple(empresa, _base(empresa, d, h), d, h, None)
        neto = next((v for c, _, v in cas_b if c == "49"), CERO) or CERO
        bimestres.append(neto)
        c56 += neto
    pagado = _pagado_tareas(empresa, anio, "simple")
    c58 = c53 - c56
    casillas += [("27", f"Tarifa SIMPLE consolidada ({tarifa} %)", None), ("46", "Impuesto SIMPLE (45 × tarifa)", c46),
                 ("47", f"Componente ICA territorial anual{f' ({tica} por mil)' if tica else ''}", c47),
                 ("48", "Valor componente SIMPLE nacional (46 − 47)", c48),
                 ("49", "Aportes al Sistema General de Pensiones a cargo del empleador", pension),
                 ("51", "Gravamen a los movimientos financieros", c51),
                 ("52", "Total descuentos (49 + mayor entre 50 y 51; tope la 48)", c52),
                 ("53", "Impuesto neto SIMPLE (48 − 52)", c53),
                 ("56", "Anticipos impuesto SIMPLE efectivamente pagados (bimestres según libros)", c56),
                 ("58" if c58 >= 0 else "64", "Saldo a pagar por impuesto SIMPLE" if c58 >= 0 else "Saldo a favor por impuesto SIMPLE", abs(c58))]
    notas.append("Casilla 50 (0,5 % de las ventas con tarjeta y medios electrónicos) y casilla 51 (GMF) son excluyentes: se toma "
                 "la mayor. La 50 requiere el certificado de la entidad adquirente; si es mayor que el GMF, reemplácelo.")
    if pagado is not None:
        notas.append(f"Pagado en los recibos 2593 registrados en Tareas: {pagado:,.0f} (incluye ICA y consumo). "
                     "Compárelo con la casilla 56 y con lo que traiga la DIAN.".replace(",", "."))
    inc = CERO
    if por_grupo[3] and _cuentas_inc(empresa):
        inc = (por_grupo[3] * INC_SIMPLE / 100).quantize(Decimal("1"))
        inc_pagado = sum(((por_grupo3 * INC_SIMPLE / 100).quantize(Decimal("1")) for por_grupo3 in
                          _grupo3_bimestres(empresa, anio, hasta)), CERO)
        casillas += [("69", "Ingresos gravados con impuesto al consumo de comidas y bebidas", por_grupo[3]),
                     ("70", "Impuesto nacional al consumo (69 × 8 %)", inc),
                     ("71", "Impuesto al consumo efectivamente pagado (bimestres según libros)", inc_pagado),
                     ("73", "Saldo a pagar por impuesto al consumo (70 − 71)", inc - inc_pagado)]
        inc = inc - inc_pagado
    notas.append("Hoja 2 (ICA por municipio), patrimonio (casillas 28 a 30), sanciones y retenciones anteriores al SIMPLE "
                 "se diligencian en el portal. Vence en abril según el último dígito del NIT.")
    total = max(c58, CERO) + max(inc, CERO)
    return casillas, cuentas, notas, total


def _cuentas_gmf(empresa):
    from empresas.models import CuentaPUC

    return list(CuentaPUC.objects.filter(empresa=empresa, movimiento=True).filter(
        Q(nombre__icontains="gravamen") | Q(nombre__icontains="4 x mil") | Q(nombre__icontains="4x1000") |
        Q(nombre__icontains="GMF")).values_list("id", flat=True))


def _grupo3_bimestres(empresa, anio, hasta):
    for n in range(6):
        d = date(anio, 2 * n + 1, 1)
        if d > hasta:
            break
        h = date(anio, 2 * n + 3, 1) - timedelta(days=1) if n < 5 else date(anio, 12, 31)
        yield _ingresos_simple(empresa, _base(empresa, d, h))[0][3]


def _pagado_tareas(empresa, anio, impuesto):
    from tareas.models import Tarea

    total, hay = CERO, False
    for t in Tarea.objects.filter(empresa=empresa, valor_pagado__isnull=False).select_related("obligacion"):
        rango = periodo(t.periodo)
        if rango and rango[0].year == anio and impuesto_de(t.obligacion.nombre if t.obligacion_id else "") == impuesto:
            total += t.valor_pagado
            hay = True
    return total if hay else None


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
    elif impuesto in ("simple", "simple_anual"):
        casillas, cuentas, notas, total = (_simple if impuesto == "simple" else _simple_anual)(empresa, b, desde, hasta, tarifa)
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
            **({"cuentas_simple": cuentas, "grupos_simple": {g: n for g, (_, n) in GRUPOS_SIMPLE.items()}} if impuesto in ("simple", "simple_anual") else {})}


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
