"""
Informe mensual al cliente: cómo le fue en el mes (si su contabilidad está en la plataforma), sus impuestos (lo que venció,
lo presentado y pagado, lo que viene), la información que entregó o falta, los compromisos y los comentarios del analista.

En borrador se recalcula cada vez; al emitirlo los datos quedan congelados, que es lo que se le envía y queda en su historial.
El mismo HTML sirve para el correo y para imprimir / guardar en PDF desde el navegador.
"""
import calendar
from datetime import date, timedelta
from decimal import Decimal
from html import escape

from django.db.models import Q, Sum
from django.utils import timezone

from .avisos import MESES
from .models import EntregaCliente, SeguimientoCliente, Tarea
from .rutina import avance

CERO = Decimal("0")


def _fin(periodo):
    return periodo.replace(day=calendar.monthrange(periodo.year, periodo.month)[1])


def _mes_atras(periodo, n):
    a, m = periodo.year, periodo.month - n
    while m < 1:
        a, m = a - 1, m + 12
    return date(a, m, 1)


def nombre_mes(periodo):
    return f"{MESES[periodo.month - 1]} de {periodo.year}"


def _contable(empresa, periodo):
    from contabilidad.models import Comprobante, Movimiento

    base = Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__estado=Comprobante.Estado.CONTABILIZADO)
    if not base.filter(comprobante__fecha__lte=_fin(periodo)).exists():
        return None
    sin_cierre = base.exclude(comprobante__clase="CIE")

    def flujo(desde, hasta, prefijos, credito):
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
        r = base.filter(q, comprobante__fecha__lte=_fin(periodo)).aggregate(d=Sum("debito"), c=Sum("credito"))
        d, c = r["d"] or CERO, r["c"] or CERO
        return c - d if credito else d - c

    def resultado(desde, hasta):
        i = flujo(desde, hasta, ["4"], True)
        c = flujo(desde, hasta, ["6", "7"], False)
        g = flujo(desde, hasta, ["5"], False)
        return {"ingresos": i, "costos": c, "gastos": g, "utilidad": i - c - g,
                "margen": round(float((i - c - g) / i * 100), 1) if i else None}

    mes = resultado(periodo, _fin(periodo))
    ant = _mes_atras(periodo, 1)
    anterior = resultado(ant, _fin(ant))
    anio = resultado(date(periodo.year, 1, 1), _fin(periodo))
    tendencia = []
    for n in range(5, -1, -1):
        p = _mes_atras(periodo, n)
        r = resultado(p, _fin(p))
        tendencia.append({"mes": f"{MESES[p.month - 1][:3]} {p.year}", **{k: r[k] for k in ("ingresos", "utilidad")}})
    activo, pasivo = saldo(["1"]), saldo(["2"], credito=True)
    saldos = {"caja_bancos": saldo(["11"]), "cartera": saldo(["13"]), "inventarios": saldo(["14"]),
              "proveedores": saldo(["22"], credito=True), "impuestos": saldo(["24"], credito=True),
              "activo": activo, "pasivo": pasivo, "patrimonio": activo - pasivo}
    return {"mes": mes, "anterior": anterior, "anio": anio, "tendencia": tendencia, "saldos": saldos}


def _tarea(t):
    return {"obligacion": t.obligacion.nombre, "periodo": t.periodo, "fecha_limite": t.fecha_limite, "estado": t.get_estado_display(),
            "presentada": t.estado in Tarea.PRESENTADAS or t.estado == Tarea.Estado.ENTREGADA,
            "fecha_presentacion": t.fecha_presentacion, "numero_formulario": t.numero_formulario, "valor_pagado": t.valor_pagado}


def calcular(empresa, periodo, observaciones=""):
    fin = _fin(periodo)
    ficha = getattr(empresa, "ficha", None)
    tareas = Tarea.objects.filter(empresa=empresa).exclude(estado=Tarea.Estado.NO_APLICA).select_related("obligacion")
    vencieron = [_tarea(t) for t in tareas.filter(fecha_limite__range=(periodo, fin)).order_by("fecha_limite")]
    proximas = [_tarea(t) for t in tareas.filter(fecha_limite__gt=fin, fecha_limite__lte=fin + timedelta(days=45))
                .exclude(estado__in=Tarea.CIERRAN).order_by("fecha_limite")]
    entregas = [{"documento": e.documento, "desde": e.desde, "hasta": e.hasta, "recibido": e.recibido}
                for e in EntregaCliente.objects.filter(empresa=empresa, desde__lte=fin, hasta__gte=periodo).order_by("desde", "documento")]
    seg = SeguimientoCliente.objects.filter(empresa=empresa).exclude(compromiso="").select_related("responsable")
    compromisos = [{"compromiso": s.compromiso, "fecha": s.fecha_compromiso, "responsable": s.responsable.nombre if s.responsable else "",
                    "cumplido": s.cumplido}
                   for s in seg.filter(Q(cumplido=False, creado__date__lte=fin) | Q(creado__date__range=(periodo, fin))).order_by("fecha_compromiso")[:40]]
    return {
        "cliente": empresa.razon_social, "nit": f"{empresa.nit}-{empresa.dv}" if empresa.dv else empresa.nit,
        "periodo": f"{periodo:%Y-%m}", "mes": nombre_mes(periodo),
        "analista": ficha.analista.nombre if ficha and ficha.analista else "",
        "contable": _contable(empresa, periodo),
        "impuestos": {"vencieron": vencieron, "proximas": proximas,
                      "pagado": sum((t["valor_pagado"] or CERO for t in vencieron), CERO)},
        "entregas": entregas, "compromisos": compromisos, "rutina": avance(empresa, periodo),
        "observaciones": observaciones, "generado": timezone.localdate(),
    }


# --- HTML (correo e impresión) ----------------------------------------------------------------

def _pesos(v):
    if v in (None, ""):
        return "—"
    v = Decimal(str(v))
    s = f"{abs(v):,.0f}".replace(",", ".")
    return f"-${s}" if v < 0 else f"${s}"


def _f(v):
    if not v:
        return "—"
    d = v if isinstance(v, date) else date.fromisoformat(str(v)[:10])
    return f"{d.day} {MESES[d.month - 1][:3]} {d.year}"


TD = "padding:6px 8px;border-bottom:1px solid #e3e6eb;font-size:13px"
TH = "padding:6px 8px;background:#f6f7fb;font-size:12px;text-align:left;color:#475467"


def _tabla(titulos, filas):
    cab = "".join(f"<th style='{TH}'>{escape(t)}</th>" for t in titulos)
    cuerpo = "".join("<tr>" + "".join(f"<td style='{TD}'>{c}</td>" for c in f) + "</tr>" for f in filas)
    return f"<table style='border-collapse:collapse;width:100%;margin:6px 0 14px'><tr>{cab}</tr>{cuerpo}</table>"


def _h(t):
    return f"<h3 style='font-size:16px;margin:22px 0 6px;color:#1d2430;border-bottom:2px solid #2f6fde;padding-bottom:4px'>{escape(t)}</h3>"


def html(d):
    partes = [f"""<div style="font-family:Arial,Helvetica,sans-serif;color:#1d2430;max-width:720px;margin:auto">
<p style="color:#667085;font-size:12px;margin:0">Kaizen BG S.A.S. · Informe mensual</p>
<h2 style="margin:4px 0 0;font-size:22px">{escape(d['cliente'])}</h2>
<p style="margin:2px 0 0;color:#475467">NIT {escape(d['nit'])} · {escape(d['mes'].capitalize())}{' · Analista: ' + escape(d['analista']) if d.get('analista') else ''}</p>"""]
    if d.get("observaciones"):
        partes.append(_h("Comentarios de su analista"))
        partes.append("".join(f"<p style='margin:4px 0;font-size:14px'>{escape(x)}</p>" for x in str(d["observaciones"]).splitlines() if x.strip()))
    c = d.get("contable")
    if c:
        m, a, y = c["mes"], c["anterior"], c["anio"]
        partes.append(_h("Resultados"))
        filas = [[n, _pesos(m[k]), _pesos(a[k]), _pesos(y[k])] for k, n in
                 (("ingresos", "Ingresos"), ("costos", "Costo de ventas"), ("gastos", "Gastos"), ("utilidad", "<b>Utilidad</b>"))]
        filas.append(["Margen", f"{m['margen']}%" if m["margen"] is not None else "—", f"{a['margen']}%" if a["margen"] is not None else "—",
                      f"{y['margen']}%" if y["margen"] is not None else "—"])
        partes.append(_tabla(["", "Este mes", "Mes anterior", "Acumulado del año"], filas))
        partes.append(_tabla(["Últimos 6 meses", "Ingresos", "Utilidad"], [[t["mes"], _pesos(t["ingresos"]), _pesos(t["utilidad"])] for t in c["tendencia"]]))
        s = c["saldos"]
        partes.append(_h(f"Situación al cierre de {d['mes']}"))
        partes.append(_tabla(["Concepto", "Saldo"], [[n, _pesos(s[k])] for k, n in (
            ("caja_bancos", "Caja y bancos"), ("cartera", "Cartera y cuentas por cobrar"), ("inventarios", "Inventarios"),
            ("proveedores", "Proveedores"), ("impuestos", "Impuestos por pagar"), ("activo", "<b>Total activo</b>"),
            ("pasivo", "<b>Total pasivo</b>"), ("patrimonio", "<b>Patrimonio</b>"))]))
    i = d["impuestos"]
    partes.append(_h("Impuestos y obligaciones"))
    if i["vencieron"]:
        partes.append(_tabla(["Obligación", "Periodo", "Vencía", "Estado", "Formulario", "Pagado"],
                             [[escape(t["obligacion"]), escape(t["periodo"]), _f(t["fecha_limite"]),
                               ("✔ " if t["presentada"] else "") + escape(t["estado"]), escape(t["numero_formulario"] or "—"), _pesos(t["valor_pagado"])]
                              for t in i["vencieron"]]))
        if Decimal(str(i["pagado"] or 0)):
            partes.append(f"<p style='font-size:13px;margin:0 0 8px'>Total pagado en el mes: <b>{_pesos(i['pagado'])}</b></p>")
    else:
        partes.append("<p style='font-size:13px'>No vencieron obligaciones en el mes.</p>")
    if i["proximas"]:
        partes.append("<p style='font-size:13px;margin:10px 0 0'><b>Próximos vencimientos</b></p>")
        partes.append(_tabla(["Obligación", "Periodo", "Vence"], [[escape(t["obligacion"]), escape(t["periodo"]), _f(t["fecha_limite"])] for t in i["proximas"]]))
    if d.get("entregas"):
        partes.append(_h("Información recibida"))
        partes.append(_tabla(["Documento", "Periodo", "Estado"], [[escape(e["documento"]), f"{_f(e['desde'])} – {_f(e['hasta'])}",
                                                                   "✔ Recibido" if e["recibido"] else "<b style='color:#b42318'>Pendiente</b>"]
                                                                  for e in d["entregas"]]))
    if d.get("compromisos"):
        partes.append(_h("Compromisos"))
        partes.append(_tabla(["Compromiso", "Fecha", "Responsable", "Estado"], [[escape(x["compromiso"]), _f(x["fecha"]), escape(x["responsable"] or "—"),
                                                                                  "✔ Cumplido" if x["cumplido"] else "Pendiente"]
                                                                                 for x in d["compromisos"]]))
    r = d.get("rutina") or {}
    if r.get("total"):
        partes.append(f"<p style='font-size:13px;color:#475467'>Avance de la rutina contable del mes: {r['hechos']} de {r['total']} actividades ({r['porcentaje']}%).</p>")
    partes.append("<p style='color:#667085;font-size:12px;margin-top:24px'>Informe preparado por Kaizen BG S.A.S. con la información "
                  f"disponible al {_f(d.get('generado'))}. Responda este correo si tiene preguntas.</p></div>")
    return "".join(partes)
