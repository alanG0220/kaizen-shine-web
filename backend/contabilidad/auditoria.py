"""
Auditoría automática y estricta de cada mes, como la haría un revisor fiscal.

Cada regla devuelve hallazgos con su gravedad:
- CRITICO: impide cerrar el mes. Solo el administrador puede cerrar igual, escribiendo una justificación que queda
  registrada en la bitácora (quién, cuándo y por qué).
- ADVERTENCIA: se informa en el cierre y en el tablero; no bloquea.

Las reglas usan el PUC comercial (1105 caja, 1110/1120 bancos, 13 deudores, 1330 anticipos, 1399 deterioro, 2205 proveedores).
Ninguna regla modifica la contabilidad: solo la revisa.
"""
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Q, Sum

from .models import Comprobante, Movimiento

CERO = Decimal("0")
CRITICO, ADVERTENCIA = "CRITICO", "ADVERTENCIA"
# Cuentas que por naturaleza llevan saldo contrario (depreciaciones, deterioros, amortizaciones, provisiones)
CONTRARIAS = ("deprecia", "deterioro", "amortiza", "provisi", "agotamiento", "(cr)", "(db)", "devoluciones", "descuentos")
MIN_JUSTIFICACION = 20


@dataclass
class Hallazgo:
    regla: str
    gravedad: str
    titulo: str
    detalle: str
    norma: str = ""
    valor: Decimal = CERO
    evidencia: list = field(default_factory=list)  # [{"texto", "comprobante_id"?, "cuenta"?, "tercero"?}]


def _uvt(anio):
    from nomina.models import ParametroAnual

    p = ParametroAnual.objects.filter(anio__lte=anio).order_by("-anio").first() or ParametroAnual.objects.order_by("anio").first()
    return Decimal(p.uvt) if p else Decimal("52374")  # UVT 2026 si aún no hay parámetros cargados


def _saldos(empresa, hasta, prefijos):
    filtro = Q()
    for p in prefijos:
        filtro |= Q(cuenta__codigo__startswith=p)
    return (Movimiento.objects.filter(filtro, comprobante__empresa=empresa, comprobante__fecha__lte=hasta)
            .values("cuenta__codigo", "cuenta__nombre").annotate(d=Sum("debito"), c=Sum("credito")))


def _mes(anio, mes):
    desde = date(anio, mes, 1)
    hasta = (date(anio + (mes == 12), mes % 12 + 1, 1)) - timedelta(days=1)
    return desde, hasta


# ------------------------------------------------------------------------------------------------ reglas
def r_comprobantes_descuadrados(empresa, desde, hasta, **_):
    qs = (Comprobante.objects.filter(empresa=empresa, fecha__gte=desde, fecha__lte=hasta)
          .annotate(d=Sum("movimientos__debito"), c=Sum("movimientos__credito")))
    malos = [c for c in qs if (c.d or CERO) != (c.c or CERO)]
    if malos:
        yield Hallazgo("descuadre", CRITICO, f"{len(malos)} comprobantes descuadrados",
                       "Débitos y créditos no son iguales: los estados financieros no son confiables.",
                       "Partida doble (Decreto 2420 de 2015, marco conceptual)", sum(abs((c.d or CERO) - (c.c or CERO)) for c in malos),
                       [{"texto": f"{c.clase}-{c.numero} del {c.fecha}: diferencia {(c.d or CERO) - (c.c or CERO)}", "comprobante_id": c.id}
                        for c in malos[:20]])


def r_bancos_negativos(empresa, hasta, **_):
    for r in _saldos(empresa, hasta, ("1110", "1120")):
        saldo = (r["d"] or CERO) - (r["c"] or CERO)
        if saldo < 0:
            yield Hallazgo("banco_negativo", CRITICO, f"Banco con saldo negativo: {r['cuenta__codigo']} {r['cuenta__nombre']}",
                           f"Saldo de {saldo:,.0f}. Si es real, es un sobregiro (pasivo 2105); si no, faltan consignaciones por registrar.",
                           "Presentación de activos y pasivos (NIIF para Pymes, sección 4)", saldo,
                           [{"texto": "Revise la conciliación bancaria del mes", "cuenta": r["cuenta__codigo"]}])


def r_caja(empresa, desde, hasta, uvt, **_):
    for r in _saldos(empresa, hasta, ("1105",)):
        saldo = (r["d"] or CERO) - (r["c"] or CERO)
        if saldo < 0:
            yield Hallazgo("caja_negativa", CRITICO, f"Caja con saldo negativo: {r['cuenta__codigo']}",
                           f"Saldo de {saldo:,.0f}: no puede salir más efectivo del que entró.", "", saldo,
                           [{"texto": "Revise los egresos pagados en efectivo", "cuenta": r["cuenta__codigo"]}])
        elif saldo > uvt * 100:
            yield Hallazgo("caja_alta", ADVERTENCIA, f"Caja alta: {r['cuenta__codigo']} con {saldo:,.0f}",
                           "Más de 100 UVT en caja al cierre. Verifique con arqueo físico; si la caja se usa como puente de "
                           "bancos, corrija los registros.", "Control interno; arqueo de caja", saldo,
                           [{"texto": "Haga arqueo y compare con el saldo", "cuenta": r["cuenta__codigo"]}])
    # Gastos bancarios contra caja: la caja no paga comisiones bancarias
    comps = (Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta,
                                       cuenta__codigo__startswith="5305").values_list("comprobante_id", flat=True))
    puente = (Movimiento.objects.filter(comprobante_id__in=list(comps), cuenta__codigo__startswith="1105", credito__gt=0)
              .select_related("comprobante"))
    if puente:
        yield Hallazgo("caja_puente", ADVERTENCIA, f"{len(puente)} gastos bancarios pagados desde caja",
                       "Las comisiones e intereses bancarios los descuenta el banco, no la caja: la caja se está usando como puente.",
                       "Control interno", sum((m.credito for m in puente), CERO),
                       [{"texto": f"{m.comprobante.clase}-{m.comprobante.numero} del {m.comprobante.fecha}: {m.credito:,.0f}",
                         "comprobante_id": m.comprobante_id} for m in puente[:20]])


def r_efectivo_771_5(empresa, desde, hasta, uvt, **_):
    """Pagos en efectivo de más de 100 UVT a un mismo tercero en una operación: no son deducibles (art. 771-5 E.T.)."""
    tope = uvt * 100
    pagos = (Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta,
                                       cuenta__codigo__startswith="1105", credito__gt=tope)
             .select_related("comprobante"))
    lista = []
    for m in pagos:
        tercero = (Movimiento.objects.filter(comprobante_id=m.comprobante_id, tercero__isnull=False).select_related("tercero")
                   .values_list("tercero__nombre", flat=True).first())
        lista.append({"texto": f"{m.comprobante.clase}-{m.comprobante.numero} del {m.comprobante.fecha}: {m.credito:,.0f} a {tercero or 'sin tercero'}",
                      "comprobante_id": m.comprobante_id})
    if lista:
        yield Hallazgo("efectivo_771_5", CRITICO, f"{len(lista)} pagos en efectivo de más de 100 UVT",
                       f"Cada pago en efectivo por encima de {tope:,.0f} (100 UVT) no es deducible en renta, sin importar el total anual.",
                       "Art. 771-5 E.T., parágrafo 1", sum((m.credito for m in pagos), CERO), lista[:20])


def r_naturaleza(empresa, hasta, **_):
    contrarias = []
    for r in _saldos(empresa, hasta, ("1", "2", "3")):
        nombre = (r["cuenta__nombre"] or "").lower()
        if any(x in nombre for x in CONTRARIAS):
            continue
        saldo = (r["d"] or CERO) - (r["c"] or CERO)
        cod = r["cuenta__codigo"]
        if cod.startswith(("1110", "1120", "1105")):
            continue  # ya revisadas en bancos y caja
        if (cod[0] == "1" and saldo < -1) or (cod[0] in "23" and saldo > 1):
            contrarias.append((cod, r["cuenta__nombre"], saldo))
    if contrarias:
        yield Hallazgo("naturaleza", ADVERTENCIA, f"{len(contrarias)} cuentas con saldo contrario a su naturaleza",
                       "Un activo con saldo crédito o un pasivo con saldo débito suele ser un anticipo mal clasificado o un error de registro.",
                       "Presentación (NIIF para Pymes, sección 4)", CERO,
                       [{"texto": f"{c} {n}: {s:,.0f}", "cuenta": c} for c, n, s in contrarias[:30]])


def r_anticipos(empresa, hasta, **_):
    """Anticipos (1330) a personas naturales con más de 90 días sin legalizar."""
    from . import servicios as S

    try:
        r = S.cartera(empresa, "CXC", hasta, cuentas=["1330"])
    except Exception:  # noqa: BLE001
        return
    viejos = [(t["nombre"], d) for t in r["terceros"] for d in t["documentos"] if d["saldo"] > 0 and d["dias_vencido"] > 90]
    if viejos:
        yield Hallazgo("anticipos", ADVERTENCIA, f"{len(viejos)} anticipos con más de 90 días sin legalizar",
                       "Un anticipo sin factura ni soporte se vuelve un préstamo (con intereses presuntos si es a un socio) o un gasto sin soporte.",
                       "Art. 35 E.T. (préstamos a socios); art. 771-2 E.T. (soporte de costos)", sum((d["saldo"] for _, d in viejos), CERO),
                       [{"texto": f"{n}: {d['documento']} por {d['saldo']:,.0f}, {d['dias_vencido']} días", "tercero": n} for n, d in viejos[:20]])


def r_cartera_sin_deterioro(empresa, hasta, **_):
    from . import servicios as S

    try:
        r = S.cartera(empresa, "CXC", hasta, cuentas=["1305", "1310"])
    except Exception:  # noqa: BLE001
        return
    vieja = sum((d["saldo"] for t in r["terceros"] for d in t["documentos"] if d["saldo"] > 0 and d["dias_vencido"] > 360), CERO)
    if not vieja:
        return
    deterioro = sum((-((x["d"] or CERO) - (x["c"] or CERO)) for x in _saldos(empresa, hasta, ("1399",))), CERO)
    if deterioro < vieja:
        yield Hallazgo("deterioro", ADVERTENCIA, "Cartera de más de un año sin deterioro suficiente",
                       f"Hay {vieja:,.0f} vencidos hace más de 360 días y el deterioro (1399) es {deterioro:,.0f}.",
                       "NIIF para Pymes, sección 11.21; art. 145 E.T. y Decreto 187 de 1975 (deducción fiscal)", vieja - deterioro,
                       [{"texto": "Revise la cartera por edades en Contabilidad › Cartera"}])


def r_dian_sin_registrar(empresa, desde, hasta, **_):
    from documentos.models import Documento

    hace_30 = hasta - timedelta(days=30)
    pend = Documento.objects.filter(empresa=empresa, fecha__lte=hace_30, en_listado_dian=True).exclude(estado__in=["APR", "EXP"])
    n = pend.count()
    if n:
        total = pend.aggregate(t=Sum("total"))["t"] or CERO
        yield Hallazgo("dian_sin_registrar", CRITICO, f"{n} facturas de la DIAN con más de 30 días sin contabilizar",
                       "Costos y gastos que no se deducen e IVA que no se descuenta; además, la DIAN los ve y la contabilidad no.",
                       "Art. 771-2 E.T.; art. 616-1 E.T. (factura electrónica)", total,
                       [{"texto": f"{d.prefijo}{d.numero} del {d.fecha} · {d.tercero or ''} · {d.total:,.0f}"} for d in pend.select_related("tercero")[:20]])


def r_sin_tercero(empresa, desde, hasta, **_):
    qs = (Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta,
                                    tercero__isnull=True)
          .filter(Q(cuenta__codigo__startswith="13") | Q(cuenta__codigo__startswith="22") | Q(cuenta__codigo__startswith="23")
                  | Q(cuenta__codigo__startswith="2365") | Q(cuenta__codigo__startswith="2408"))
          .select_related("comprobante"))
    n = qs.count()
    if n:
        yield Hallazgo("sin_tercero", ADVERTENCIA, f"{n} movimientos de cartera, proveedores o impuestos sin tercero",
                       "Sin tercero no hay estado de cuenta, certificado de retención ni exógena correcta.",
                       "Resolución DIAN de información exógena (reporte por tercero)", CERO,
                       [{"texto": f"{m.comprobante.clase}-{m.comprobante.numero} · cuenta {m.cuenta_id}", "comprobante_id": m.comprobante_id} for m in qs[:20]])


def r_inventario_negativo(empresa, **_):
    from inventario.models import MovimientoInventario

    neg = (MovimientoInventario.objects.filter(empresa=empresa).values("producto__producto__nombre")
           .annotate(q=Sum("cantidad")).filter(q__lt=0))
    if neg:
        yield Hallazgo("inventario_negativo", CRITICO, f"{len(neg)} productos con existencia negativa",
                       "No se puede vender ni consumir lo que no ha entrado: faltan compras por causar o hay salidas de más.",
                       "Costo de ventas (NIIF para Pymes, sección 13)", CERO,
                       [{"texto": f"{x['producto__producto__nombre']}: {x['q']}"} for x in neg[:20]])


def r_diferencias_caja_pos(empresa, desde, hasta, **_):
    from pos.models import Turno

    qs = Turno.objects.filter(punto_venta__empresa=empresa, cerrado__date__gte=desde, cerrado__date__lte=hasta).exclude(diferencia=0).exclude(
        diferencia__isnull=True)
    sin_revisar = qs.filter(revisado__isnull=True)
    if sin_revisar.exists():
        yield Hallazgo("caja_pos", ADVERTENCIA, f"{sin_revisar.count()} cierres de caja con diferencia sin revisar",
                       "Cada faltante o sobrante debe revisarlo el administrador antes del cierre contable.", "Control interno",
                       sum((t.diferencia for t in sin_revisar), CERO),
                       [{"texto": f"{t.punto_venta.nombre} {t.cerrado:%d/%m}: {t.diferencia:,.0f}"} for t in sin_revisar.select_related("punto_venta")[:20]])


REGLAS = [r_comprobantes_descuadrados, r_bancos_negativos, r_caja, r_efectivo_771_5, r_naturaleza, r_anticipos,
          r_cartera_sin_deterioro, r_dian_sin_registrar, r_sin_tercero, r_inventario_negativo, r_diferencias_caja_pos]


def auditar(empresa, anio, mes):
    desde, hasta = _mes(anio, mes)
    uvt = _uvt(anio)
    hallazgos, errores = [], []
    for regla in REGLAS:
        try:
            hallazgos.extend(regla(empresa=empresa, desde=desde, hasta=hasta, uvt=uvt))
        except Exception as e:  # noqa: BLE001 - una regla que falla no tumba la auditoría; se informa
            errores.append(f"{regla.__name__}: {e}")
    hallazgos.sort(key=lambda h: (h.gravedad != CRITICO, -abs(h.valor)))
    return {"anio": anio, "mes": mes, "desde": desde, "hasta": hasta, "uvt": uvt,
            "criticos": sum(1 for h in hallazgos if h.gravedad == CRITICO),
            "advertencias": sum(1 for h in hallazgos if h.gravedad == ADVERTENCIA),
            "hallazgos": [asdict(h) for h in hallazgos], "reglas": len(REGLAS), "errores": errores}
