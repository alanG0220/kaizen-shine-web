from empresas.modulos import COSTOS, ConModulo
from django.db.models import Exists, OuterRef, Q
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from empresas.models import es_admin_org, es_plataforma
from empresas.tenancy import ConEmpresaActiva, empresa_activa, rol_en

from .models import GrupoInventario, ProductoEmpresa, catalogo_visible
from .servicios import activar


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def catalogo(request):
    """Catálogo visible para la organización, marcando qué está activo en la empresa activa."""
    e = empresa_activa(request)
    qs = catalogo_visible(e.organizacion).select_related("grupo", "unidad").annotate(
        activo_en_empresa=Exists(ProductoEmpresa.objects.filter(empresa=e, producto=OuterRef("pk"), activo=True))
    )
    p = request.query_params
    if p.get("grupo"):
        qs = qs.filter(Q(grupo_id=p["grupo"]) | Q(grupo__padre_id=p["grupo"]))
    if p.get("buscar"):
        qs = qs.filter(Q(nombre__icontains=p["buscar"]) | Q(sinonimos__icontains=p["buscar"]) | Q(codigo__icontains=p["buscar"]))
    if p.get("solo_activos") == "1":
        qs = qs.filter(activo_en_empresa=True)
    grupos = GrupoInventario.objects.filter(Q(organizacion__isnull=True) | Q(organizacion=e.organizacion))
    return Response({
        "grupos": [{"id": g.id, "codigo": g.codigo, "nombre": g.nombre, "materia_prima": g.es_materia_prima} for g in grupos],
        "productos": [
            {"id": x.id, "codigo": x.codigo, "nombre": x.nombre, "grupo": x.grupo.nombre, "grupo_id": x.grupo_id,
             "unidad": x.unidad.nombre, "tarifa_iva": x.tarifa_iva, "global": x.organizacion_id is None,
             "activo": x.activo_en_empresa}
            for x in qs[:1000]
        ],
    })


class ActivarEntrada(serializers.Serializer):
    productos = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    grupos = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    activo = serializers.BooleanField(default=True)


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def activar_productos(request):
    """Activa o desactiva productos/grupos en la empresa activa. Solo contador o administrador."""
    e = empresa_activa(request)
    if rol_en(request, e) not in ("ADM", "CON"):
        return Response({"error": "Solo el contador o un administrador puede activar productos"}, status=403)
    d = ActivarEntrada(data=request.data)
    d.is_valid(raise_exception=True)
    return Response(activar(e, d.validated_data["productos"], d.validated_data["grupos"], d.validated_data["activo"]))
