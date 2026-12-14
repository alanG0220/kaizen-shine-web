"""
Envío de correos con Resend (https://resend.com) por su API HTTP.

Variables de entorno:
- RESEND_API_KEY: llave de Resend. Sin ella no se envía nada (útil en desarrollo): se registra en el log.
- CORREO_REMITENTE: remitente verificado, ej. "Kaizen BG <notificaciones@kaizengbsas.com>".
"""
import json
import logging
import os
import urllib.error
import urllib.request

log = logging.getLogger(__name__)
URL_RESEND = "https://api.resend.com/emails"


def enviar_correo(para, asunto, html, texto="", responder_a=None, idempotencia=None, adjuntos=None) -> bool:
    """Envía un correo. Devuelve True si Resend lo aceptó. Nunca lanza excepción al llamador."""
    llave = os.environ.get("RESEND_API_KEY", "")
    remitente = os.environ.get("CORREO_REMITENTE", "Kaizen BG <notificaciones@kaizengbsas.com>")
    destinatarios = [para] if isinstance(para, str) else list(para)
    if not llave:
        log.info("Correo NO enviado (falta RESEND_API_KEY): %s → %s", asunto, destinatarios)
        return False
    cuerpo = {"from": remitente, "to": destinatarios, "subject": asunto, "html": html}
    if texto:
        cuerpo["text"] = texto
    if responder_a:
        cuerpo["reply_to"] = responder_a
    if adjuntos:  # [{"filename": ..., "content": base64}]
        cuerpo["attachments"] = adjuntos
    cabeceras = {"Authorization": f"Bearer {llave}", "Content-Type": "application/json", "User-Agent": "kaizen-backend"}
    if idempotencia:
        cabeceras["Idempotency-Key"] = idempotencia[:256]
    req = urllib.request.Request(URL_RESEND, data=json.dumps(cuerpo).encode(), headers=cabeceras, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return 200 <= r.status < 300
    except urllib.error.HTTPError as e:
        log.error("Resend rechazó el correo '%s': %s %s", asunto, e.code, e.read()[:300])
    except Exception:  # noqa: BLE001
        log.exception("No se pudo enviar el correo '%s'", asunto)
    return False
