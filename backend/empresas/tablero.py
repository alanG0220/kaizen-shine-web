"""
Tablero de la empresa: indicadores del mes contra el mes anterior, tendencia de 12 meses y recordatorios
(lo pendiente que hay que atender). Solo muestra lo de los módulos que la empresa tiene activos.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from . import modulos as M

CERO = Decimal("0")


def _mes(fecha, atras=0):
    a, m = fecha.year, fecha.month - atras
    while m <= 0:
        m += 12
        a -= 1
    inicio = date(a, m, 1)
    fin = (date(a + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    return inicio, fin


def _cambio(actual, anterior):
    if not anterior:
        return None
    return round(float((actual - anterior) / abs(anterior) * 100), 1)


def _contable(empresa, hoy):
    from contabilidad.models import Comprobante, Movimiento

    base = Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__estado=Comprobante.Estado.CONTABILIZADO)
    sin_cierre = base.exclude(comprobante__clase="CIE")

    def resultado(desde, hasta, prefijos, credito):
        q = Q()
        for p in prefijos:
            q |= Q(cuenta__codigo__startswith=p)
        r = sin_cierre.filter(q, comprobante__fecha__range=(desde, hasta)).aggregate(d=Sum("debito"), c=Sum("credito"))
        d, c = r["d"] or CERO, r["c"] or CERO
        return c - d if credito else d - c

    def saldo(prefijos, credito=False):
        q = Q()
        for p in prefijos:
            q |= Q(cuenta__codigo__startswith=p)
        r = base.filter(q, comprobante__fecha__lte=hoy).aggregate(d=Sum("debito"), c=Sum("credito"))
        d, c = r["d"] or CERO, r["c"] or CERO
        return c - d if credito else d - c

    meses = []
    for atras in range(11, -1, -1):
        i, f = _mes(hoy, atras)
        ingresos = resultado(i, f, ["4"], True)
        gastos = resultado(i, f, ["5"], False)
        costos = resultado(i, f, ["6", "7"], False)
        meses.append({"mes": f"{i:%Y-%m}", "ingresos": ingresos, "gastos": gastos, "costos": costos,
                      "utilidad": ingresos - gastos - costos})
    act, ant = meses[-1], meses[-2]
    kpis = []
    for clave, nombre in (("ingresos", "Ingresos del mes"), ("costos", "Costo de ventas"), ("gastos", "Gastos"), ("utilidad", "Utilidad")):
        kpis.append({"clave": clave, "nombre": nombre, "valor": act[clave], "anterior": ant[clave], "cambio": _cambio(act[clave], ant[clave]),
                     "bueno_si_sube": clave in ("ingresos", "utilidad")})
    margen = round(float(act["utilidad"] / act["ingresos"] * 100), 1) if act["ingresos"] else None
    saldos = [
        {"clave": "disponible", "nombre": "Caja y bancos", "valor": saldo(["11"])},
        {"clave": "cartera", "nombre": "Cartera (clientes)", "valor": saldo(["1305"])},
        {"clave": "proveedores", "nombre": "Proveedores", "valor": saldo(["22"], credito=True)},
        {"clave": "impuestos", "nombre": "Impuestos por pagar", "valor": saldo(["24"], credito=True)},
    ]
    return {"kpis": kpis, "margen": margen, "saldos": saldos, "tendencia": meses}


def _pos(empresa, hoy):
    from pos.models import Venta

    ventas = Venta.objects.filter(punto_venta__empresa=empresa, estado__in=["CER", "ENV"], cerrada__isnull=False)
    i, f = _mes(hoy)
    ia, fa = _mes(hoy, 1)

    def suma(qs):
        r = qs.aggregate(t=Sum("total"), b=Sum("base"), n=Count("id"), p=Sum("propina"))
        return {"total": r["t"] or CERO, "base": r["b"] or CERO, "n": r["n"], "propinas": r["p"] or CERO}

    mes = suma(ventas.filter(cerrada__date__range=(i, f)))
    anterior = suma(ventas.filter(cerrada__date__range=(ia, min(fa, ia + (hoy - i)))))  # mismo tramo del mes anterior
    dias = []
    for n in range(29, -1, -1):
        d = hoy - timedelta(days=n)
        r = ventas.filter(cerrada__date=d).aggregate(t=Sum("total"), n=Count("id"))
        dias.append({"dia": d, "total": r["t"] or CERO, "ventas": r["n"]})
    return {"mes": mes, "mismo_tramo_anterior": anterior, "cambio": _cambio(mes["total"], anterior["total"]),
            "ticket_promedio": (mes["total"] / mes["n"]).quantize(Decimal("1")) if mes["n"] else CERO,
            "hoy": dias[-1], "ultimos_30": dias}


def _recordatorios(empresa, activos, hoy):
    r = []

    def add(n, texto, ir, nivel="media"):
        if n:
            r.append({"n": n, "texto": texto, "ir": ir, "nivel": nivel})

    if M.CONTABILIDAD in activos:
        from contabilidad.models import ExtractoBancario, Pendiente
        from documentos.models import Documento

        add(Documento.objects.filter(empresa=empresa, estado__in=["IMP", "PRO", "REV", "PEN"]).count(),
            "facturas de proveedores por causar o aprobar", "documentos")
        add(Pendiente.objects.filter(empresa=empresa).count(), "documentos que no se pudieron contabilizar", "contabilidad", "alta")
        add(ExtractoBancario.objects.filter(empresa=empresa, estado="ABI").count(), "conciliaciones bancarias abiertas", "contabilidad")
        sin_radian = Documento.objects.filter(empresa=empresa, forma_pago="2", tiene_xml=True,
                                              fecha__gte=hoy - timedelta(days=60)).exclude(
            eventos_radian__estado__in=["ENV", "COL"]).distinct().count()
        add(sin_radian, "facturas a crédito sin acuse RADIAN (últimos 60 días)", "documentos")
    if M.FACTURACION in activos or M.POS in activos:
        from facturacion_electronica.models import DocumentoElectronico

        add(DocumentoElectronico.objects.filter(empresa=empresa, estado__in=["REC", "ERR"]).count(),
            "documentos electrónicos rechazados o con error", "fe", "alta")
    if M.POS in activos:
        from pos.models import Turno, Venta

        add(Turno.objects.filter(punto_venta__empresa=empresa, estado="CER").count(), "turnos de caja por revisar", "auditoria-caja")
        add(Venta.objects.filter(punto_venta__empresa=empresa, estado="CER", cerrada__lt=timezone.now() - timedelta(hours=24)).count(),
            "ventas POS sin enviar a la DIAN hace más de un día", "caja", "alta")
    from tareas.models import Tarea

    tareas = Tarea.objects.filter(empresa=empresa).exclude(estado__in=Tarea.CIERRAN)
    add(tareas.filter(fecha_limite__lt=hoy).count(), "obligaciones vencidas", "tareas", "alta")
    add(tareas.filter(fecha_limite__range=(hoy, hoy + timedelta(days=7))).count(), "obligaciones que vencen esta semana", "tareas")
    return r


def tablero(empresa):
    hoy = timezone.localdate()
    activos = M.activos(empresa)
    d = {"hoy": hoy, "empresa": empresa.razon_social, "modulos": sorted(activos), "recordatorios": _recordatorios(empresa, activos, hoy)}
    if M.CONTABILIDAD in activos and empresa.programa_contable == "KAI":
        d["contable"] = _contable(empresa, hoy)
    if M.POS in activos:
        d["pos"] = _pos(empresa, hoy)
    return d
