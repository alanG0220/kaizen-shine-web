"""
Del manual operativo al trabajo de cada mes.

- Rutina mensual: los procedimientos del manual (paso, actividad, responsable, evidencia) se vuelven la lista de chequeo
  del mes de cada cliente. Se crea al abrirla; si el manual cambia, «regenerar» actualiza los pasos sin perder los hechos.
- Entregas del cliente: cada documento del manual con frecuencia diaria, semanal, quincenal o mensual abre una ventana
  (semana, quincena o mes). Si a la fecha esperada no se ha marcado como recibido, se le recuerda al cliente por correo
  (máximo 3 recordatorios, cada 3 días). «Ocasional» no genera recordatorios.
"""
import calendar
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from html import escape

from django.db import transaction
from django.utils import timezone

from config.correo import enviar_correo

from .avisos import _fecha
from .models import EntregaCliente, FichaCliente, PasoRutina

F = EntregaCliente.Frecuencia
DIAS_ENTRE_AVISOS = 3
MAX_AVISOS = 3


def _norm(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "")) if unicodedata.category(c) != "Mn").strip().upper()


def frecuencia(texto):
    t = _norm(texto)
    if t.startswith("DIARI"):
        return F.DIARIA
    if t.startswith("SEMAN"):
        return F.SEMANAL
    if t.startswith("QUINCEN"):
        return F.QUINCENAL
    if t.startswith("MENSU"):
        return F.MENSUAL
    return None  # ocasional, anual, a solicitud…: sin recordatorio automático


def ventana(frec, dia):
    """(desde, hasta, esperado) de la ventana que contiene `dia`."""
    if frec in (F.DIARIA, F.SEMANAL):
        desde = dia - timedelta(days=dia.weekday())
        hasta = desde + timedelta(days=6)
        return desde, hasta, hasta + timedelta(days=2)  # martes siguiente
    if frec == F.QUINCENAL:
        if dia.day <= 15:
            desde, hasta = dia.replace(day=1), dia.replace(day=15)
        else:
            desde, hasta = dia.replace(day=16), dia.replace(day=calendar.monthrange(dia.year, dia.month)[1])
        return desde, hasta, hasta + timedelta(days=3)
    desde = dia.replace(day=1)
    hasta = dia.replace(day=calendar.monthrange(dia.year, dia.month)[1])
    return desde, hasta, hasta + timedelta(days=5)


def documentos(ficha):
    salida = []
    for d in (ficha.manual or {}).get("documentos") or []:
        nombre = str(d.get("documento") or "").strip()[:200]
        f = frecuencia(d.get("frecuencia"))
        if nombre and f:
            salida.append((nombre, f, str(d.get("medio") or "")[:120]))
    return salida


def asegurar_entregas(ficha, hoy=None):
    """Crea la ventana actual y la anterior de cada documento periódico del manual."""
    hoy = hoy or timezone.localdate()
    creadas = 0
    for nombre, f, medio in documentos(ficha):
        actual = ventana(f, hoy)
        anterior = ventana(f, actual[0] - timedelta(days=1))
        for desde, hasta, esperado in (anterior, actual):
            _, nueva = EntregaCliente.objects.get_or_create(
                empresa=ficha.empresa, documento=nombre, desde=desde,
                defaults={"frecuencia": f, "medio": medio, "hasta": hasta, "esperado": esperado})
            creadas += nueva
    return creadas


def mes(texto=None, hoy=None):
    if texto:
        a, m = str(texto)[:7].split("-")
        return date(int(a), int(m), 1)
    return (hoy or timezone.localdate()).replace(day=1)


def _pasos_del_manual(ficha):
    for p in (ficha.manual or {}).get("procedimientos") or []:
        nombre = str(p.get("nombre") or "Procedimiento").strip()[:200]
        for i, paso in enumerate(p.get("pasos") or []):
            actividad = str(paso.get("actividad") or "").strip()
            if actividad:
                yield nombre, i, actividad[:500], str(paso.get("responsable") or "")[:120], str(paso.get("evidencia") or "")[:200]


@transaction.atomic
def generar_rutina(ficha, periodo, regenerar=False):
    """Crea los pasos del mes desde el manual. Con `regenerar`, alinea con el manual actual conservando lo hecho."""
    actuales = {(r.procedimiento, r.actividad): r for r in PasoRutina.objects.filter(empresa=ficha.empresa, periodo=periodo)}
    if actuales and not regenerar:
        return 0
    vistos, n = set(), 0
    for orden, (proc, i, act, resp, evid) in enumerate(_pasos_del_manual(ficha)):
        clave = (proc, act)
        vistos.add(clave)
        r = actuales.get(clave)
        if r:
            r.orden, r.responsable, r.evidencia = orden, resp, evid
            r.save(update_fields=["orden", "responsable", "evidencia"])
        else:
            PasoRutina.objects.create(empresa=ficha.empresa, periodo=periodo, procedimiento=proc, orden=orden, actividad=act,
                                      responsable=resp, evidencia=evid)
            n += 1
    for clave, r in actuales.items():
        if clave not in vistos and not r.hecho:
            r.delete()
    return n


def avance(empresa, periodo):
    qs = PasoRutina.objects.filter(empresa=empresa, periodo=periodo)
    total = qs.count()
    hechos = qs.filter(hecho=True).count()
    return {"total": total, "hechos": hechos, "porcentaje": round(100 * hechos / total) if total else None}


# --- Recordatorios al cliente ---------------------------------------------------------------

def por_recordar(organizacion, hoy=None):
    hoy = hoy or timezone.localdate()
    qs = (EntregaCliente.objects.filter(empresa__organizacion=organizacion, recibido=False, esperado__lte=hoy, avisos__lt=MAX_AVISOS)
          .select_related("empresa__ficha__analista").order_by("desde"))
    grupos = defaultdict(list)
    for e in qs:
        if e.ultimo_aviso and (hoy - e.ultimo_aviso).days < DIAS_ENTRE_AVISOS:
            continue
        if e.hasta < hoy - timedelta(days=45):  # muy vieja: ya no se persigue por correo
            continue
        grupos[e.empresa].append(e)
    return grupos


def _correo(empresa, entregas):
    filas = "".join(
        f"<tr><td style='padding:6px 10px;border-bottom:1px solid #e3e6eb'>{escape(e.documento)}</td>"
        f"<td style='padding:6px 10px;border-bottom:1px solid #e3e6eb'>{_fecha(e.desde)} al {_fecha(e.hasta)}</td>"
        f"<td style='padding:6px 10px;border-bottom:1px solid #e3e6eb'>{escape(e.medio or '—')}</td></tr>" for e in entregas)
    html = f"""<div style="font-family:Arial,sans-serif;color:#1d2430;max-width:620px">
<p>Estimado cliente <b>{escape(empresa.razon_social)}</b>:</p>
<p>Aún no hemos recibido la siguiente información, necesaria para mantener su contabilidad al día:</p>
<table style="border-collapse:collapse;width:100%;font-size:14px">
<tr style="background:#f6f7fb"><th align="left" style="padding:6px 10px">Documento</th>
<th align="left" style="padding:6px 10px">Periodo</th><th align="left" style="padding:6px 10px">Medio de entrega</th></tr>
{filas}</table>
<p>Le agradecemos enviarla lo antes posible. Si ya la envió, puede ignorar este mensaje.</p>
<p>Cordialmente,<br>Kaizen BG S.A.S.</p>
<p style="color:#667085;font-size:12px">Mensaje automático según el manual operativo acordado. Responda este correo si tiene alguna duda.</p></div>"""
    texto = (f"Estimado cliente {empresa.razon_social}:\nAún no hemos recibido:\n"
             + "\n".join(f"- {e.documento} ({e.desde:%d/%m} al {e.hasta:%d/%m})" for e in entregas)
             + "\nLe agradecemos enviarla lo antes posible.\nKaizen BG S.A.S.")
    return html, texto


def vista_previa(organizacion, hoy=None):
    return [{"empresa_id": emp.id, "cliente": emp.razon_social,
             "correo": getattr(getattr(emp, "ficha", None), "correo_avisos", ""),
             "documentos": [{"id": e.id, "documento": e.documento, "desde": e.desde, "hasta": e.hasta, "avisos": e.avisos} for e in ents]}
            for emp, ents in por_recordar(organizacion, hoy).items()]


def recordar(organizacion, hoy=None, solo=None):
    """Un correo por cliente con lo que no ha entregado. Antes asegura las ventanas de todos los clientes con manual."""
    hoy = hoy or timezone.localdate()
    for ficha in FichaCliente.objects.filter(empresa__organizacion=organizacion, empresa__activa=True).exclude(manual={}):
        asegurar_entregas(ficha, hoy)
    r = {"enviados": 0, "documentos": 0, "sin_correo": [], "fallidos": []}
    for empresa, entregas in por_recordar(organizacion, hoy).items():
        if solo is not None and empresa.id not in solo:
            continue
        ficha = getattr(empresa, "ficha", None)
        correo = (ficha.correo_avisos if ficha else "").strip()
        if not correo:
            r["sin_correo"].append(empresa.razon_social)
            continue
        html, texto = _correo(empresa, entregas)
        responder = ficha.analista.correo if ficha and ficha.analista and ficha.analista.correo else None
        clave = f"entregas-{empresa.id}-{hoy:%Y%m%d}"
        if not enviar_correo(correo, f"Kaizen · Información pendiente de {empresa.razon_social}", html, texto,
                             responder_a=responder, idempotencia=clave):
            r["fallidos"].append(empresa.razon_social)
            continue
        EntregaCliente.objects.filter(pk__in=[e.pk for e in entregas]).update(ultimo_aviso=hoy)
        for e in entregas:
            EntregaCliente.objects.filter(pk=e.pk).update(avisos=e.avisos + 1)
        r["enviados"] += 1
        r["documentos"] += len(entregas)
    return r
