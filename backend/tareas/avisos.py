"""
Avisos de vencimiento al cliente: un correo por cliente con sus obligaciones que vencen en los
próximos días, para que envíe a tiempo la información. Al enviarse, cada tarea queda con
«Aviso al cliente: Enviado» y una actualización en su historial.
"""
from collections import defaultdict
from datetime import timedelta
from html import escape

from django.db import transaction
from django.utils import timezone

from config.correo import enviar_correo

from .models import Comentario, Tarea

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def _fecha(d):
    return f"{DIAS[d.weekday()]} {d.day} de {MESES[d.month - 1]}"


def pendientes(organizacion, dias=7, hoy=None):
    """Tareas abiertas con aviso pendiente que vencen entre hoy y dentro de `dias`, agrupadas por cliente."""
    hoy = hoy or timezone.localdate()
    qs = (Tarea.objects.filter(organizacion=organizacion, aviso_cliente=Tarea.Aviso.PENDIENTE, entregado=False,
                               fecha_limite__gte=hoy, fecha_limite__lte=hoy + timedelta(days=dias))
          .exclude(estado__in=Tarea.CIERRAN)
          .select_related("empresa__ficha", "obligacion", "analista").order_by("fecha_limite"))
    por_cliente = defaultdict(list)
    for t in qs:
        por_cliente[t.empresa].append(t)
    return por_cliente


def _correo(empresa, tareas):
    filas = "".join(
        f"<tr><td style='padding:6px 10px;border-bottom:1px solid #e3e6eb'>{escape(t.obligacion.nombre)}</td>"
        f"<td style='padding:6px 10px;border-bottom:1px solid #e3e6eb'>{escape(t.periodo)}</td>"
        f"<td style='padding:6px 10px;border-bottom:1px solid #e3e6eb'><b>{_fecha(t.fecha_limite)}</b></td></tr>"
        for t in tareas)
    primera = min(t.fecha_interna or t.fecha_limite for t in tareas)
    html = f"""<div style="font-family:Arial,sans-serif;color:#1d2430;max-width:620px">
<p>Estimado cliente <b>{escape(empresa.razon_social)}</b>:</p>
<p>Le recordamos las obligaciones que vencen en los próximos días:</p>
<table style="border-collapse:collapse;width:100%;font-size:14px">
<tr style="background:#f6f7fb"><th align="left" style="padding:6px 10px">Obligación</th>
<th align="left" style="padding:6px 10px">Periodo</th><th align="left" style="padding:6px 10px">Fecha límite</th></tr>
{filas}</table>
<p>Para presentarlas a tiempo, por favor envíenos la información y los soportes pendientes a más tardar el
<b>{_fecha(primera)}</b>. Si ya los envió, puede ignorar este mensaje.</p>
<p>Cordialmente,<br>Kaizen GB S.A.S.</p>
<p style="color:#667085;font-size:12px">Mensaje automático del control de obligaciones de Kaizen. Responda este
correo si tiene alguna duda.</p></div>"""
    texto = (f"Estimado cliente {empresa.razon_social}:\nLe recordamos las obligaciones que vencen en los próximos días:\n"
             + "\n".join(f"- {t.obligacion.nombre} ({t.periodo}): {_fecha(t.fecha_limite)}" for t in tareas)
             + f"\nPor favor envíenos la información pendiente a más tardar el {_fecha(primera)}.\nKaizen GB S.A.S.")
    return html, texto


def vista_previa(organizacion, dias=7, hoy=None):
    salida = []
    for empresa, tareas in pendientes(organizacion, dias, hoy).items():
        ficha = getattr(empresa, "ficha", None)
        salida.append({
            "empresa_id": empresa.id, "cliente": empresa.razon_social, "correo": ficha.correo_avisos if ficha else "",
            "tareas": [{"id": t.id, "obligacion": t.obligacion.nombre, "periodo": t.periodo, "fecha_limite": t.fecha_limite}
                       for t in tareas],
        })
    return salida


def enviar(organizacion, usuario=None, dias=7, hoy=None, solo=None):
    """Envía un correo por cliente. `solo`: ids de empresas a avisar (todas si es None)."""
    r = {"enviados": 0, "tareas_avisadas": 0, "sin_correo": [], "fallidos": []}
    hoy = hoy or timezone.localdate()
    for empresa, tareas in pendientes(organizacion, dias, hoy).items():
        if solo is not None and empresa.id not in solo:
            continue
        ficha = getattr(empresa, "ficha", None)
        correo = (ficha.correo_avisos if ficha else "").strip()
        if not correo:
            r["sin_correo"].append(empresa.razon_social)
            continue
        html, texto = _correo(empresa, tareas)
        responder = next((t.analista.correo for t in tareas if t.analista and t.analista.correo), None)
        clave = f"aviso-{empresa.id}-{hoy:%Y%m%d}-" + "-".join(str(t.id) for t in tareas)
        asunto = f"Kaizen · Vencimientos próximos de {empresa.razon_social}"
        if not enviar_correo(correo, asunto, html, texto, responder_a=responder, idempotencia=clave):
            r["fallidos"].append(empresa.razon_social)
            continue
        with transaction.atomic():
            for t in tareas:
                t.aviso_cliente = Tarea.Aviso.ENVIADO
                t.save(update_fields=["aviso_cliente", "actualizada"])
                Comentario.objects.create(tarea=t, autor=usuario, texto=f"Aviso de vencimiento enviado a {correo}.")
        r["enviados"] += 1
        r["tareas_avisadas"] += len(tareas)
    return r
