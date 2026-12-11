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


def _fechas(request):
    from datetime import date

    hoy = date.today()
    desde = date.fromisoformat(request.query_params.get("desde") or hoy.replace(day=1).isoformat())
    hasta = date.fromisoformat(request.query_params.get("hasta") or hoy.isoformat())
    if hasta < desde or (hasta - desde).days > 400:
        raise ValueError("Elija un rango de máximo un año.")
    return desde, hasta


@api_view(["GET"])
@permission_classes([ConEmpresaActiva])
def tablero_rol(request):
    """?rol=gerente|restaurantero|cajero&desde&hasta&punto — tablero de la empresa activa según el rol."""
    from . import modulos as M
    from . import tableros_rol as T

    e = empresa_activa(request)
    rol = rol_en(request, e)
    pedido = request.query_params.get("rol", "gerente")
    try:
        desde, hasta = _fechas(request)
    except ValueError as err:
        return Response({"error": str(err) or "Fechas no válidas (AAAA-MM-DD)."}, status=400)
    activos = M.activos(e)
    punto = None
    if request.query_params.get("punto"):
        from pos.models import PuntoVenta

        punto = PuntoVenta.objects.filter(empresa=e, pk=request.query_params["punto"]).first()
    if pedido == "restaurantero":
        if not {M.POS, M.COSTOS} <= activos:
            return Response({"error": "El tablero del restaurantero necesita los módulos de punto de venta y costos."}, status=400)
        return Response(T.restaurantero(e, desde, hasta, punto))
    if pedido == "cajero":
        if M.POS not in activos:
            return Response({"error": "La empresa no tiene el punto de venta activo."}, status=400)
        return Response(T.cajero(e, punto))
    if pedido != "gerente":
        return Response({"error": "Tablero no válido."}, status=400)
    return Response({**T.gerente(e, desde, hasta), "rol_usuario": rol})


@api_view(["GET"])
def tablero_contador(request):
    """Todas las empresas que el usuario ve, con su estado (cierre, por causar, obligaciones)."""
    from rest_framework.permissions import IsAuthenticated  # noqa: F401 - la vista exige sesión por defecto

    from . import tableros_rol as T

    return Response(T.contador(request.user))
