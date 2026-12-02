from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .models import Empresa
from .parametrizacion import PARTES, CopiaNoPermitida, copiar, origenes_permitidos
from .tenancy import ConEmpresaActiva, empresa_activa


class CopiaEntrada(serializers.Serializer):
    origen = serializers.IntegerField()
    partes = serializers.ListField(child=serializers.ChoiceField(choices=PARTES), required=False)
    reemplazar = serializers.BooleanField(default=False)


@api_view(["GET"])
@permission_classes([ConEmpresaActiva])
def origenes(request):
    """Empresas y plantillas desde las que se puede copiar parametrización a la empresa activa."""
    destino = empresa_activa(request)
    qs = origenes_permitidos(request.user).exclude(pk=destino.pk).filter(activa=True).distinct()
    return Response({
        "partes": PARTES,
        "origenes": [
            {"id": e.id, "razon_social": e.razon_social, "programa_contable": e.programa_contable,
             "plantilla": e.es_plantilla, "publica": e.plantilla_publica}
            for e in qs.order_by("-es_plantilla", "razon_social")
        ],
    })


@api_view(["POST"])
@permission_classes([ConEmpresaActiva])
def copiar_parametrizacion(request):
    """Copia la parametrización de `origen` a la empresa activa (X-Empresa)."""
    destino = empresa_activa(request)
    e = CopiaEntrada(data=request.data)
    e.is_valid(raise_exception=True)
    origen = origenes_permitidos(request.user).filter(pk=e.validated_data["origen"]).first()
    if origen is None:
        return Response({"error": "Empresa origen no encontrada"}, status=404)
    try:
        r = copiar(origen, destino, e.validated_data.get("partes"), usuario=request.user,
                   reemplazar=e.validated_data["reemplazar"])
    except CopiaNoPermitida as err:
        return Response({"error": str(err)}, status=403)
    return Response(r.__dict__)


# ------------------------------------------------------------------ impuestos y tipos de documento
def _solo_kaizen(request):
    from .models import es_cliente

    return Response({"error": "Solo el equipo contable puede ver o cambiar la parametrización."}, status=403) \
        if es_cliente(request.user) else None


@api_view(["GET"])
@permission_classes([ConEmpresaActiva])
def auditoria_impuestos(request):
    """Revisión de impuestos de la empresa activa: tarifas manuales y cuentas de otra tarifa."""
    from .impuestos import auditar

    if (r := _solo_kaizen(request)):
        return r
    hallazgos = auditar(empresa_activa(request))
    return Response({"total": len(hallazgos), "hallazgos": [h.__dict__ for h in hallazgos]})


@api_view(["GET"])
@permission_classes([ConEmpresaActiva])
def tipos_documento(request):
    """Catálogo de tipos de documento por área y cuáles tiene configurados la empresa activa."""
    from .models import TipoComprobante
    from .modulos import activos
    from .tipos_documento import por_area

    empresa = empresa_activa(request)
    contratados = activos(empresa)
    configurados = {}
    for t in TipoComprobante.objects.filter(empresa=empresa, activo=True):
        configurados.setdefault(t.clase, []).append({"id": t.id, "codigo_programa": t.codigo_programa, "nombre": t.nombre})
    return Response([
        {"area": area, "tipos": [
            {"codigo": c.codigo, "nombre": c.nombre, "contable": c.contable, "electronico": c.electronico,
             "codigo_dian": c.codigo_dian, "efectos": list(c.efectos), "nota": c.nota,
             "modulo": c.modulo, "contratado": c.modulo in contratados,
             "configurados": configurados.get(c.codigo, [])}
            for c in clases]}
        for area, clases in por_area().items()
    ])


class PredeterminadosEntrada(serializers.Serializer):
    retenciones = serializers.BooleanField(default=True)
    areas = serializers.ListField(child=serializers.CharField(), required=False)


@api_view(["POST"])
@permission_classes([ConEmpresaActiva])
def crear_predeterminados(request):
    """Crea en la empresa activa las retenciones legales y los tipos de documento que le faltan."""
    from .impuestos import crear_predeterminados as crear_retenciones
    from .tipos_documento import crear_tipos

    if (r := _solo_kaizen(request)):
        return r
    e = PredeterminadosEntrada(data=request.data)
    e.is_valid(raise_exception=True)
    empresa = empresa_activa(request)
    retenciones = crear_retenciones(empresa) if e.validated_data["retenciones"] else []
    tipos = crear_tipos(empresa, e.validated_data.get("areas"))
    return Response({"retenciones": [str(i) for i in retenciones], "tipos_documento": [str(t) for t in tipos]})
