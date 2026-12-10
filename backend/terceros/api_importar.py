from django.http import HttpResponse
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from empresas.models import Acceso, es_admin_org, es_plataforma

from . import importar as I


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser])
def importar(request):
    """GET: plantilla. POST multipart {archivo, registrar, actualizar}: carga masiva de terceros (catálogo global)."""
    puede = es_plataforma(request.user) or es_admin_org(request.user) or Acceso.objects.filter(
        usuario=request.user, rol__in=("ADM", "CON")).exists()
    if not puede:
        return Response({"error": "La carga de terceros es del administrador o el contador."}, status=403)
    if request.method == "GET":
        r = HttpResponse(I.plantilla(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = 'attachment; filename="plantilla-terceros-kaizen.xlsx"'
        return r
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith((".xlsx", ".xlsm")):
        return Response({"error": "Adjunte el Excel de terceros (.xlsx)."}, status=400)
    si = lambda k: str(request.data.get(k, "")).lower() in ("1", "true", "si")  # noqa: E731
    actualizar = si("actualizar")
    if actualizar and not es_plataforma(request.user):
        return Response({"error": "Reemplazar datos de terceros existentes (de todas las empresas) lo hace Kaizen."}, status=403)
    return Response(I.importar(archivo, registrar=si("registrar"), actualizar=actualizar).dict())
