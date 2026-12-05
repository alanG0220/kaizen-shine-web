"""Alarmas tributarias y seguimiento de reformas (novedades normativas)."""
from datetime import date

from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from empresas.models import es_admin_org, es_plataforma

from .alarmas import alarmas as calcular
from .models import NovedadNormativa


def _puede_ver(request):
    if es_plataforma(request.user) or es_admin_org(request.user):
        return True
    from empresas.models import Acceso

    return Acceso.objects.filter(usuario=request.user, rol__in=("ADM", "CON")).exists()


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def alarmas(request):
    if not _puede_ver(request):
        return Response({"alarmas": []})
    return Response({"alarmas": calcular(), "edita": es_plataforma(request.user)})


class NovedadSerializer(serializers.ModelSerializer):
    estado_nombre = serializers.CharField(source="get_estado_display", read_only=True)

    class Meta:
        model = NovedadNormativa
        fields = ["id", "titulo", "norma", "estado", "estado_nombre", "impuestos", "vigencia_desde", "resumen", "enlace",
                  "tablas_actualizadas", "actualizada"]


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def novedades(request):
    if request.method == "GET":
        if not _puede_ver(request):
            return Response([])
        return Response(NovedadSerializer(NovedadNormativa.objects.all(), many=True).data)
    if not es_plataforma(request.user):
        return Response({"error": "Las novedades normativas las registra Kaizen."}, status=403)
    s = NovedadSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    s.save()
    return Response(s.data, status=201)


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def novedad(request, pk):
    if not es_plataforma(request.user):
        return Response({"error": "Las novedades normativas las registra Kaizen."}, status=403)
    n = NovedadNormativa.objects.filter(pk=pk).first()
    if n is None:
        raise NotFound("Novedad no encontrada.")
    s = NovedadSerializer(n, data=request.data, partial=True)
    s.is_valid(raise_exception=True)
    s.save()
    return Response(s.data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def tarifas(request):
    from .alarmas import tarifas_para_facturar

    try:
        fecha = date.fromisoformat(request.query_params.get("fecha", "")) if request.query_params.get("fecha") else date.today()
    except ValueError:
        return Response({"error": "Fecha no válida."}, status=400)
    return Response(tarifas_para_facturar(fecha))
