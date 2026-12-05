"""
Portal del cliente: lo que ve el usuario de la empresa cliente (perfil «CLI», fijo en su empresa).

- Qué información debe entregar y cuál está atrasada, y subir los soportes (quedan privados; el analista los revisa).
- Sus impuestos: próximos vencimientos y lo presentado/pagado de los últimos meses.
- Sus compromisos pendientes (solo el compromiso, nunca las notas internas de la firma).
- Sus informes mensuales emitidos.
- Escribirle a su analista (queda en el seguimiento del cliente).
"""
from datetime import timedelta

from django.http import FileResponse
from django.utils import timezone
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from empresas.models import es_cliente

from . import rutina as R
from .models import EntregaCliente, InformeMensual, SeguimientoCliente, SoporteCliente, Tarea

EXTENSIONES = {"pdf", "jpg", "jpeg", "png", "heic", "xlsx", "xls", "csv", "xml", "zip", "docx", "doc", "txt"}
MAXIMO = 20 * 1024 * 1024


class UsuarioCliente(BasePermission):
    message = "El portal es para los usuarios de la empresa cliente."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and es_cliente(request.user))


def _empresa(request):
    e = request.user.perfil.empresa_cliente
    if e is None or not e.activa:
        raise NotFound("Su empresa no está activa.")
    return e


def _soporte_json(s):
    return {"id": s.id, "nombre": s.nombre, "tamano": s.tamano, "descripcion": s.descripcion, "creado": s.creado,
            "entrega": s.entrega_id, "revisado": s.revisado,
            "subido_por": (s.subido_por.get_full_name() or s.subido_por.get_username()) if s.subido_por_id else ""}


@api_view(["GET"])
@permission_classes([UsuarioCliente])
def resumen(request):
    e = _empresa(request)
    hoy = timezone.localdate()
    ficha = getattr(e, "ficha", None)
    if ficha:
        R.asegurar_entregas(ficha, hoy)
    entregas = EntregaCliente.objects.filter(empresa=e).filter(hasta__gte=hoy - timedelta(days=45)).prefetch_related("soportes")
    tareas = Tarea.objects.filter(empresa=e).exclude(estado=Tarea.Estado.NO_APLICA).select_related("obligacion")
    analista = ficha.analista if ficha and ficha.analista else None
    return Response({
        "cliente": e.razon_social,
        "analista": {"nombre": analista.nombre, "correo": analista.correo} if analista else None,
        "entregas": [{"id": x.id, "documento": x.documento, "frecuencia": x.get_frecuencia_display(), "medio": x.medio, "desde": x.desde,
                      "hasta": x.hasta, "esperado": x.esperado, "recibido": x.recibido, "atrasado": not x.recibido and x.esperado <= hoy,
                      "soportes": len(x.soportes.all())}
                     for x in entregas.order_by("recibido", "-desde", "documento")[:60]],
        "proximas": [{"obligacion": t.obligacion.nombre, "periodo": t.periodo, "fecha_limite": t.fecha_limite, "estado": t.get_estado_display()}
                     for t in tareas.filter(fecha_limite__gte=hoy, fecha_limite__lte=hoy + timedelta(days=60))
                     .exclude(estado__in=Tarea.CIERRAN).order_by("fecha_limite")[:30]],
        "presentadas": [{"obligacion": t.obligacion.nombre, "periodo": t.periodo, "fecha_limite": t.fecha_limite, "estado": t.get_estado_display(),
                         "numero_formulario": t.numero_formulario, "valor_pagado": t.valor_pagado, "fecha_presentacion": t.fecha_presentacion}
                        for t in tareas.filter(estado__in=(*Tarea.PRESENTADAS, Tarea.Estado.ENTREGADA),
                                               fecha_limite__gte=hoy - timedelta(days=120)).order_by("-fecha_limite")[:30]],
        "compromisos": [{"compromiso": s.compromiso, "fecha": s.fecha_compromiso, "vencido": bool(s.fecha_compromiso and s.fecha_compromiso < hoy)}
                        for s in SeguimientoCliente.objects.filter(empresa=e, cumplido=False).exclude(compromiso="").order_by("fecha_compromiso")[:30]],
        "informes": [{"periodo": f"{i.periodo:%Y-%m}", "emitido_en": i.emitido_en}
                     for i in InformeMensual.objects.filter(empresa=e, estado=InformeMensual.Estado.EMITIDO)[:24]],
        "soportes": [_soporte_json(s) for s in SoporteCliente.objects.filter(empresa=e).select_related("subido_por")[:30]],
    })


@api_view(["POST"])
@permission_classes([UsuarioCliente])
@parser_classes([MultiPartParser])
def subir(request):
    e = _empresa(request)
    archivos = request.FILES.getlist("archivo")
    if not archivos:
        return Response({"error": "Adjunte al menos un archivo."}, status=400)
    entrega = None
    if request.data.get("entrega"):
        entrega = EntregaCliente.objects.filter(pk=request.data["entrega"], empresa=e).first()
        if entrega is None:
            raise NotFound()
    creados = []
    for a in archivos[:20]:
        ext = a.name.rsplit(".", 1)[-1].lower() if "." in a.name else ""
        if ext not in EXTENSIONES:
            return Response({"error": f"«{a.name}»: tipo de archivo no permitido."}, status=400)
        if a.size > MAXIMO:
            return Response({"error": f"«{a.name}» supera 20 MB."}, status=400)
    for a in archivos[:20]:
        creados.append(SoporteCliente.objects.create(empresa=e, entrega=entrega, archivo=a, nombre=a.name[:200], tamano=a.size,
                                                     descripcion=str(request.data.get("descripcion") or "")[:300], subido_por=request.user))
    que = entrega.documento if entrega else (creados[0].descripcion or "soportes")
    SeguimientoCliente.objects.create(empresa=e, tipo=SeguimientoCliente.Tipo.ENTREGA, usuario=request.user, cumplido=True,
                                      texto=f"El cliente subió {len(creados)} archivo(s) desde el portal: {que}.")
    return Response([_soporte_json(s) for s in creados], status=201)


@api_view(["POST"])
@permission_classes([UsuarioCliente])
@parser_classes([JSONParser])
def mensaje(request):
    e = _empresa(request)
    texto = str(request.data.get("texto") or "").strip()
    if not texto:
        return Response({"texto": ["Escriba su mensaje."]}, status=400)
    SeguimientoCliente.objects.create(empresa=e, tipo=SeguimientoCliente.Tipo.NOVEDAD, usuario=request.user,
                                      texto=f"Mensaje del cliente desde el portal: {texto[:3000]}")
    ficha = getattr(e, "ficha", None)
    if ficha and ficha.analista and ficha.analista.correo:
        from html import escape

        from config.correo import enviar_correo

        enviar_correo(ficha.analista.correo, f"Portal · Mensaje de {e.razon_social}",
                      f"<p><b>{escape(request.user.get_full_name() or request.user.get_username())}</b> ({escape(e.razon_social)}) escribió:</p>"
                      f"<p style='white-space:pre-wrap'>{escape(texto[:3000])}</p>", texto[:3000])
    return Response({"ok": True}, status=201)


@api_view(["GET"])
@permission_classes([UsuarioCliente])
def informe(request, periodo):
    from .informe import html

    e = _empresa(request)
    try:
        p = R.mes(periodo)
    except (ValueError, TypeError):
        raise NotFound()
    inf = InformeMensual.objects.filter(empresa=e, periodo=p, estado=InformeMensual.Estado.EMITIDO).first()
    if inf is None:
        raise NotFound()
    return Response({"periodo": periodo, "html": html(inf.datos)})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def archivo(request, pk):
    """Descarga un soporte: el cliente solo los de su empresa; el personal de la firma los de su organización."""
    from .api import organizacion

    s = SoporteCliente.objects.filter(pk=pk).select_related("empresa").first()
    if s is None:
        raise NotFound()
    if es_cliente(request.user):
        if s.empresa_id != request.user.perfil.empresa_cliente_id:
            raise NotFound()
    elif s.empresa.organizacion_id != organizacion(request).id:
        raise NotFound()
    try:
        f = s.archivo.open("rb")
    except FileNotFoundError:
        raise NotFound("El archivo ya no está disponible.")
    return FileResponse(f, as_attachment=True, filename=s.nombre)


# --- Lado de la firma: soportes recibidos del cliente ------------------------------------------

@api_view(["GET"])
def soportes_de_cliente(request, pk):
    from .api import PersonalDeLaFirma
    from .expediente import _empresa as empresa_de_org

    if not PersonalDeLaFirma().has_permission(request, None):
        raise PermissionDenied()
    e = empresa_de_org(request, pk)
    return Response([_soporte_json(s) for s in SoporteCliente.objects.filter(empresa=e).select_related("subido_por")[:200]])


@api_view(["PATCH"])
@parser_classes([JSONParser])
def soporte_revisado(request, pk):
    from .api import PersonalDeLaFirma, organizacion

    if not PersonalDeLaFirma().has_permission(request, None):
        raise PermissionDenied()
    s = SoporteCliente.objects.filter(pk=pk, empresa__organizacion=organizacion(request)).first()
    if s is None:
        raise NotFound()
    s.revisado = bool(request.data.get("revisado", True))
    s.save(update_fields=["revisado"])
    if s.revisado and s.entrega_id and request.data.get("marcar_recibido"):
        EntregaCliente.objects.filter(pk=s.entrega_id).update(recibido=True, recibido_en=timezone.now(), recibido_por=request.user)
    return Response(_soporte_json(s))
