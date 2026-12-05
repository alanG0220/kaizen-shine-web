"""
Correos diarios a los clientes, disparados desde GitHub Actions (gratis) en vez de un Cron Job de Render.

GitHub llama a POST /api/interno/correos-diarios/ con la cabecera X-Tarea-Token. Se valida contra TAREAS_TOKEN o, si no
existe, contra RESPALDO_TOKEN (la misma clave del respaldo nocturno), así no hay que configurar otra.
"""
import hmac
import os

from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from empresas.models import Organizacion

from . import avisos, rutina


def _clave():
    return os.environ.get("TAREAS_TOKEN") or os.environ.get("RESPALDO_TOKEN", "")


@api_view(["POST"])
@permission_classes([AllowAny])
@authentication_classes([])
def correos_diarios(request):
    esperado = _clave()
    if not esperado:
        return Response(status=404)
    if not hmac.compare_digest(request.headers.get("X-Tarea-Token", ""), esperado):
        return Response({"error": "No autorizado."}, status=403)
    resumen = {"avisos": 0, "obligaciones": 0, "recordatorios": 0, "documentos": 0, "sin_correo": 0, "fallidos": []}
    for org in Organizacion.objects.filter(activa=True):
        a = avisos.enviar(org, dias=7)
        r = rutina.recordar(org)
        resumen["avisos"] += a["enviados"]
        resumen["obligaciones"] += a["tareas_avisadas"]
        resumen["recordatorios"] += r["enviados"]
        resumen["documentos"] += r["documentos"]
        resumen["sin_correo"] += len(set(a["sin_correo"]) | set(r["sin_correo"]))
        resumen["fallidos"] += [f"{org.nombre}: {n}" for n in a["fallidos"] + r["fallidos"]]
    return Response(resumen, status=500 if resumen["fallidos"] else 200)
