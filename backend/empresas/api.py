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
