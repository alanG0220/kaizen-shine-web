"""API del segundo factor (TOTP) y de los respaldos por empresa."""
import json

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from actividad.api import entregar_sesion
from empresas.models import es_admin_org, es_plataforma
from empresas.tenancy import ConEmpresaActiva, empresa_activa

from . import respaldo, totp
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
