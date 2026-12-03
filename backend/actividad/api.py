from datetime import date, timedelta

from django.contrib.auth import get_user_model
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.views import TokenObtainPairView

from documentos.models import Documento
from empresas.models import Acceso, Empresa, empresas_de, es_admin_org, es_cliente, es_plataforma, organizacion_de
from empresas.tenancy import ConEmpresaActiva, empresa_activa

from .models import Evento, SesionTrabajo, registrar
from .reporte import productividad


def _ip(request):
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    return fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")


def entregar_sesion(request, usuario):
    """Entrega los tokens y abre la sesión de trabajo (cierra la anterior si quedó abierta)."""
    from rest_framework_simplejwt.tokens import RefreshToken

    for anterior in SesionTrabajo.objects.filter(usuario=usuario, fin__isnull=True):
        anterior.cerrar("nueva_sesion", anterior.ultimo_latido)
    sesion = SesionTrabajo.objects.create(
        usuario=usuario, ip=_ip(request), navegador=request.META.get("HTTP_USER_AGENT", "")[:250]
    )
    registrar(usuario, Evento.Accion.ENTRAR)
    refresh = RefreshToken.for_user(usuario)
    return {"refresh": str(refresh), "access": str(refresh.access_token), "sesion": sesion.id}


class EntrarView(TokenObtainPairView):
    """
    Login. Si el usuario tiene segundo factor (o su organización lo exige), la contraseña no entrega
    acceso: devuelve un desafío de 5 minutos para escribir el código de la app (o configurarla).
    """

    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        from seguridad import totp

        s = TokenObtainPairSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        usuario = s.user
        if totp.activo(usuario):
            return Response({"segundo_factor": "verificar", "desafio": totp.desafio(usuario, "verificar")})
        if totp.exigido(usuario):
            return Response({"segundo_factor": "configurar", "desafio": totp.desafio(usuario, "configurar")})
        return Response(entregar_sesion(request, usuario))


@api_view(["POST"])
def latido(request):
    """El frontend lo llama cada minuto mientras la pestaña está abierta."""
    activo = bool(request.data.get("activo"))
    empresa = empresa_activa(request, obligatoria=False)
    sesion = SesionTrabajo.objects.filter(usuario=request.user, fin__isnull=True).order_by("-inicio").first()
    if not sesion or not sesion.latido(activo, empresa=empresa):
        # Volvió después de cerrarse por inactividad: abre una nueva sesión.
        sesion = SesionTrabajo.objects.create(
            usuario=request.user, ip=_ip(request), navegador=request.META.get("HTTP_USER_AGENT", "")[:250]
        )
    return Response({"sesion": sesion.id, "activo_seg": sesion.segundos_activo})


@api_view(["POST"])
def salir(request):
    for s in SesionTrabajo.objects.filter(usuario=request.user, fin__isnull=True):
        s.cerrar("salir")
    registrar(request.user, Evento.Accion.SALIR)
    return Response({"ok": True})


class EventoEntrada(serializers.Serializer):
    accion = serializers.ChoiceField(choices=[Evento.Accion.VER])  # el resto lo registra el backend
    documento = serializers.IntegerField()
    duracion_seg = serializers.IntegerField(min_value=0, max_value=4 * 3600)


@api_view(["POST"])
@permission_classes([ConEmpresaActiva])
def evento(request):
    """Eventos medidos en el navegador (ej. cuánto tiempo estuvo abierto un documento)."""
    e = EventoEntrada(data=request.data)
    e.is_valid(raise_exception=True)
    doc = Documento.objects.filter(pk=e.validated_data["documento"], empresa=empresa_activa(request)).first()
    if not doc:
        return Response({"error": "Documento no encontrado"}, status=404)
    registrar(request.user, e.validated_data["accion"], empresa=doc.empresa, documento=doc,
              duracion_seg=e.validated_data["duracion_seg"])
    return Response({"ok": True})


def _alcance(usuario):
    """
    - Plataforma (Kaizen): todos los usuarios y empresas.
    - Administrador de organización: usuarios y empresas de su organización.
    - Contador: usuarios de las empresas donde es contador.
    - Auxiliar: solo él mismo.
    """
    User = get_user_model()
    if es_plataforma(usuario):
        return None, None
    org = organizacion_de(usuario)
    if es_admin_org(usuario):
        return User.objects.filter(perfil__organizacion=org), Empresa.objects.filter(organizacion=org)
    emp_contador = Empresa.objects.filter(
        organizacion=org, accesos__usuario=usuario, accesos__rol=Acceso.Rol.CONTADOR
    )
    if emp_contador.exists():
        return User.objects.filter(accesos__empresa__in=emp_contador).distinct(), emp_contador
    return User.objects.filter(pk=usuario.pk), empresas_de(usuario)


@api_view(["GET"])
def reporte_productividad(request):
    """Sin X-Empresa: todo el alcance del usuario. Con X-Empresa: solo tiempo y tareas en esa empresa."""
    try:
        hasta = date.fromisoformat(request.query_params.get("hasta", str(date.today())))
        desde = date.fromisoformat(request.query_params.get("desde", str(hasta - timedelta(days=6))))
    except ValueError:
        return Response({"error": "Fechas en formato AAAA-MM-DD"}, status=400)
    if es_cliente(request.user):
        return Response({"error": "El reporte de productividad es solo para el personal de la firma"}, status=403)
    usuarios, empresas = _alcance(request.user)
    # Solo se evalúa al personal interno, nunca a los usuarios de los clientes
    internos = get_user_model().objects.exclude(perfil__tipo="CLI")
    usuarios = internos if usuarios is None else usuarios.filter(pk__in=internos)
    empresa = empresa_activa(request, obligatoria=False)
    if empresa is not None:
        if empresas is not None and not empresas.filter(pk=empresa.pk).exists():
            return Response({"error": "Sin acceso al reporte de esta empresa"}, status=403)
        empresas = Empresa.objects.filter(pk=empresa.pk)
    return Response(productividad(desde, hasta, usuarios, empresas, por_empresa=empresa is not None))
