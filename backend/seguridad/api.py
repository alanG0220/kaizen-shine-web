"""API del segundo factor (TOTP) y de los respaldos por empresa."""
import hmac
import json
import os

from cryptography.fernet import InvalidToken
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from actividad.api import entregar_sesion
from empresas.models import es_admin_org, es_plataforma
from empresas.tenancy import ConEmpresaActiva, empresa_activa

from . import automaticos, respaldo, totp
from .models import SegundoFactor


class IntentosCodigo(AnonRateThrottle):
    rate = "20/min"


def _error(e, estado=400):
    return Response({"error": str(e)}, status=estado)


def _usuario(request, proposito):
    """El usuario con sesión, o el del desafío que dejó la contraseña."""
    if request.user and request.user.is_authenticated:
        return request.user
    return totp.leer_desafio(request.data.get("desafio"), proposito)


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([IntentosCodigo])
def verificar(request):
    """{desafio, codigo}: segundo paso del login. Acepta el código de la app o uno de respaldo."""
    try:
        usuario = totp.leer_desafio(request.data.get("desafio"), "verificar")
        via = totp.verificar(usuario, request.data.get("codigo"))
    except totp.ErrorSegundoFactor as e:
        return _error(e)
    datos = entregar_sesion(request, usuario)
    if via == "respaldo":
        quedan = len(SegundoFactor.objects.get(usuario=usuario).codigos_respaldo)
        datos["aviso"] = f"Entró con un código de respaldo; le quedan {quedan}."
    return Response(datos)


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([IntentosCodigo])
def iniciar(request):
    """Genera el secreto y el enlace otpauth:// para el código QR."""
    try:
        usuario = _usuario(request, "configurar")
        secreto, enlace = totp.iniciar(usuario)
    except totp.ErrorSegundoFactor as e:
        return _error(e)
    return Response({"secreto": secreto, "uri": enlace})


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([IntentosCodigo])
def activar(request):
    """{codigo[, desafio]}: confirma con la app; devuelve los códigos de respaldo (y el acceso si venía del login)."""
    con_sesion = bool(request.user and request.user.is_authenticated)
    try:
        usuario = _usuario(request, "configurar")
        codigos = totp.activar(usuario, request.data.get("codigo"))
    except totp.ErrorSegundoFactor as e:
        return _error(e)
    datos = {"codigos_respaldo": codigos}
    if not con_sesion:
        datos.update(entregar_sesion(request, usuario))
    return Response(datos)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def estado(request):
    sf = SegundoFactor.objects.filter(usuario=request.user, activo=True).first()
    return Response({"activo": bool(sf), "exigido": totp.exigido(request.user), "activado": sf.activado if sf else None,
                     "codigos_respaldo": len(sf.codigos_respaldo) if sf else 0})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def desactivar(request):
    try:
        totp.desactivar(request.user, request.data.get("codigo"))
    except totp.ErrorSegundoFactor as e:
        return _error(e)
    return Response({"activo": False})


@api_view(["GET"])
@permission_classes([ConEmpresaActiva])
def descargar_respaldo(request):
    """Respaldo completo de la empresa activa (JSON). Solo administradores de la organización o de la plataforma."""
    if not (es_plataforma(request.user) or es_admin_org(request.user)):
        return Response({"error": "Solo el administrador descarga respaldos."}, status=403)
    e = empresa_activa(request)
    datos = respaldo.exportar(e)
    nombre = f"respaldo-{e.nit}-{timezone.localtime():%Y%m%d-%H%M}.json"
    r = HttpResponse(json.dumps(datos, ensure_ascii=False, default=str), content_type="application/json")
    r["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return r


@api_view(["GET"])
@permission_classes([ConEmpresaActiva])
def respaldos_automaticos(request):
    """Respaldos nocturnos guardados de la empresa activa."""
    if not (es_plataforma(request.user) or es_admin_org(request.user)):
        return Response({"error": "Solo el administrador ve los respaldos."}, status=403)
    e = empresa_activa(request)
    return Response({"respaldos": [{"nombre": n, "fecha": n[:10]} for n in automaticos.listar(e)],
                     "configurado": bool(os.environ.get("RESPALDO_TOKEN"))})


@api_view(["GET"])
@permission_classes([ConEmpresaActiva])
def descargar_automatico(request, nombre):
    if not (es_plataforma(request.user) or es_admin_org(request.user)):
        return Response({"error": "Solo el administrador descarga respaldos."}, status=403)
    e = empresa_activa(request)
    try:
        contenido = automaticos.abrir(e, nombre)
    except (FileNotFoundError, OSError):
        return Response({"error": "Ese respaldo no existe."}, status=404)
    except InvalidToken:
        return Response({"error": "No se pudo descifrar: el respaldo se hizo con otra clave (RESPALDO_CLAVE)."}, status=409)
    r = HttpResponse(contenido, content_type="application/json")
    r["Content-Disposition"] = f'attachment; filename="respaldo-{e.nit}-{nombre[:10]}.json"'
    return r


@api_view(["POST"])
@permission_classes([AllowAny])
@authentication_classes([])
def ejecutar_respaldos(request):
    """Lo llama el programador de tareas cada noche con la cabecera X-Respaldo-Token (variable RESPALDO_TOKEN)."""
    esperado = os.environ.get("RESPALDO_TOKEN", "")
    if not esperado:
        return Response(status=404)
    if not hmac.compare_digest(request.headers.get("X-Respaldo-Token", ""), esperado):
        return Response({"error": "No autorizado."}, status=403)
    r = automaticos.respaldar_todas()
    return Response({"fecha": r["fecha"], "empresas": len(r["respaldos"]), "errores": r["errores"]},
                    status=500 if r["errores"] else 200)
