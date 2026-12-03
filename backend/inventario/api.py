from empresas.modulos import COSTOS, ConModulo
from django.db.models import Exists, OuterRef, Q
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import MultiPartParser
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


# ====================================================================== recetas y costos
@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
@parser_classes([MultiPartParser])
def importar_materias_primas(request):
    """Importa la hoja MATERIAS PRIMAS del FORMATO DE RECETAS (Excel) a la empresa activa."""
    from .recetas import importar_materias_primas as importar

    e = empresa_activa(request)
    if rol_en(request, e) not in ("ADM", "CON"):
        return Response({"error": "Solo el contador o un administrador puede importar"}, status=403)
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith((".xlsx", ".xlsm")):
        return Response({"error": "Adjunte el Excel del formato (.xlsx o .xlsm)"}, status=400)
    return Response(importar(archivo, e).__dict__)


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def recetas(request):
    """Recetas de la empresa activa con su costo por porción y % de costo."""
    from .models import Receta
    from .recetas import ErrorCosteo, costear

    salida = []
    for r in Receta.objects.filter(empresa=empresa_activa(request)).exclude(estado="INA"):
        try:
            c = costear(r)
            datos = {"costo_porcion": c.costo_porcion, "precio_sugerido": c.precio_sugerido,
                     "precio_carta": c.precio_carta, "costo_pct_carta": c.costo_pct_carta, "avisos": c.avisos}
        except ErrorCosteo as err:
            datos = {"error": str(err)}
        salida.append({"id": r.id, "codigo": r.codigo, "nombre": r.nombre, "tipo": r.get_tipo_display(),
                       "estado": r.get_estado_display(), **datos})
    return Response(salida)


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def costeo_receta(request, pk):
    """Ficha de costo de una receta (líneas, subtotal, adicionales, CIF, precio sugerido, % de costo)."""
    from dataclasses import asdict

    from .models import Receta
    from .recetas import ErrorCosteo, costear

    r = Receta.objects.filter(empresa=empresa_activa(request), pk=pk).first()
    if r is None:
        return Response({"error": "Receta no encontrada"}, status=404)
    try:
        return Response(asdict(costear(r)))
    except ErrorCosteo as err:
        return Response({"error": str(err)}, status=400)
