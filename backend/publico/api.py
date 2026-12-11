"""API pública (sin sesión): formulario de contacto de kaizengbsas.com."""
import html
import os

from django.core.cache import cache
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from config.correo import enviar_correo

from .models import SolicitudContacto

TEXTO_AUTORIZACION = (
    "Autorizo a Kaizen BG S.A.S. a tratar mis datos para responder esta solicitud, "
    "según su política de tratamiento de datos."
)
MAX_POR_HORA = 5


class ContactoEntrada(serializers.Serializer):
    nombre = serializers.CharField(max_length=100)
    empresa = serializers.CharField(max_length=120, required=False, allow_blank=True)
    correo = serializers.EmailField(max_length=120)
    telefono = serializers.CharField(max_length=20)
    mensaje = serializers.CharField(max_length=1000)
    autoriza = serializers.BooleanField()
    web = serializers.CharField(required=False, allow_blank=True)  # campo trampa

    def validate_autoriza(self, v):
        if not v:
            raise serializers.ValidationError("Debe autorizar el tratamiento de datos para que podamos responderle.")
        return v


def _ip(request):
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    return fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")


@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([])
def contacto(request):
    e = ContactoEntrada(data=request.data)
    if not e.is_valid():
        primero = next(iter(e.errors.values()))[0]
        return Response({"error": str(primero)}, status=400)
    d = e.validated_data
    if d.get("web"):  # robot: se responde OK sin guardar
        return Response({"ok": True})
    ip = _ip(request)
    clave = f"contacto:{ip}"
    if cache.get(clave, 0) >= MAX_POR_HORA:
        return Response({"error": "Demasiadas solicitudes, intente más tarde"}, status=429)
    cache.set(clave, cache.get(clave, 0) + 1, 3600)

    s = SolicitudContacto.objects.create(
        nombre=d["nombre"], empresa=d.get("empresa", ""), correo=d["correo"], telefono=d["telefono"],
        mensaje=d["mensaje"], autoriza_datos=True, autorizado_en=timezone.now(),
        texto_autorizacion=TEXTO_AUTORIZACION, ip=ip, navegador=request.META.get("HTTP_USER_AGENT", "")[:250],
    )
    x = {k: html.escape(str(v)) for k, v in d.items()}
    destino = os.environ.get("CONTACTO_DESTINO", "administracion@kaizengbsas.com")
    interno = enviar_correo(
        destino,
        f"Nueva solicitud de asesoría: {d['nombre']}" + (f" ({d['empresa']})" if d.get("empresa") else ""),
        f"""<h2>Nueva solicitud desde kaizengbsas.com</h2>
        <p><b>Nombre:</b> {x['nombre']}<br><b>Empresa:</b> {x.get('empresa', '')}<br>
        <b>Correo:</b> {x['correo']}<br><b>Teléfono:</b> {x['telefono']}</p>
        <p><b>Mensaje:</b><br>{x['mensaje']}</p>
        <p style="color:#888;font-size:12px">Autorizó el tratamiento de datos el {s.autorizado_en:%Y-%m-%d %H:%M} desde {ip}.</p>""",
        responder_a=d["correo"], idempotencia=f"contacto-interno-{s.id}",
    )
    enviar_correo(
        d["correo"],
        "Recibimos su solicitud — Kaizen BG S.A.S.",
        f"""<p>Hola {x['nombre'].split(' ')[0]},</p>
        <p>Gracias por escribirnos. Recibimos su solicitud y un asesor de Kaizen BG se comunicará con usted
        en menos de 24 horas hábiles.</p>
        <p><b>Su mensaje:</b><br>{x['mensaje']}</p>
        <p>Kaizen BG S.A.S.<br>Av. 68 #75a – 50, Bogotá</p>""",
        responder_a=destino, idempotencia=f"contacto-copia-{s.id}",
    )
    s.correo_enviado = interno
    s.save(update_fields=["correo_enviado"])
    return Response({"ok": True}, status=201)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def indicadores(request):
    """Indicadores tributarios, laborales y TRM para la página pública."""
    from .indicadores import indicadores as calcular

    datos = cache.get("publico:indicadores")
    if datos is None:
        datos = calcular()
        cache.set("publico:indicadores", datos, 30 * 60)
    r = Response(datos)
    r["Cache-Control"] = "public, max-age=1800"
    return r
