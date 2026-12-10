from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .tablero import tablero as calcular
from .tenancy import ConEmpresaActiva, empresa_activa, rol_en


@api_view(["GET"])
@permission_classes([ConEmpresaActiva])
def tablero(request):
    """Indicadores y recordatorios de la empresa activa (los clientes ven el suyo; el auxiliar también)."""
    e = empresa_activa(request)
    rol_en(request, e)
    return Response(calcular(e))
