"""
Responsabilidades (tableros) y obligaciones de la firma, administradas desde el portal: crear, editar, activar y
desactivar, sin importar el control de Google Sheets. Solo la gerencia o el administrador.

Desactivar una obligación (o un tablero completo) la saca de las fichas para asignar y deja de generar tareas;
con «cerrar_abiertas» sus tareas abiertas pasan a «No aplica». Activarla de nuevo no recrea lo cerrado.
"""
from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from . import servicios as S
from .api import PERMISOS, organizacion, puede_administrar
from .models import Obligacion, Responsabilidad, Tarea


class TableroEntrada(serializers.ModelSerializer):
    class Meta:
        model = Responsabilidad
        fields = ["nombre", "color", "orden", "activa"]
        extra_kwargs = {"color": {"required": False}, "orden": {"required": False}, "activa": {"required": False}}

    def validate_color(self, v):
        if not (len(v) == 7 and v.startswith("#")):
            raise serializers.ValidationError("Color en formato #rrggbb.")
        return v


class ObligacionEntrada(serializers.ModelSerializer):
    class Meta:
        model = Obligacion
        fields = ["responsabilidad", "nombre", "abreviatura", "calculo", "requiere_revision", "dias_internos", "activa"]
        extra_kwargs = {k: {"required": False} for k in ("abreviatura", "calculo", "requiere_revision", "dias_internos", "activa")}


def _permiso(request):
    org = organizacion(request)
    if not puede_administrar(request, org):
        return org, Response({"error": "Las responsabilidades y obligaciones las administra la gerencia."}, status=403)
    return org, None


def _obligacion_json(o):
    return {"id": o.id, "nombre": o.nombre, "abreviatura": o.abreviatura, "calculo": o.calculo,
            "requiere_revision": o.requiere_revision, "dias_internos": o.dias_internos, "activa": o.activa,
            "responsabilidad": o.responsabilidad_id, "clientes": getattr(o, "n_clientes", None)}


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def tableros(request):
    org = organizacion(request)
    if request.method == "GET":
        from django.db.models import Count

        lista = []
        for r in Responsabilidad.objects.filter(organizacion=org).prefetch_related("obligaciones"):
            obligaciones = r.obligaciones.annotate(n_clientes=Count("clientes"))
            lista.append({"id": r.id, "nombre": r.nombre, "color": r.color, "orden": r.orden, "activa": r.activa,
                          "obligaciones": [_obligacion_json(o) for o in obligaciones]})
        return Response({"tableros": lista, "administra": puede_administrar(request, org),
                         "calculos": [{"id": c.value, "nombre": c.label} for c in Obligacion.Calculo]})
    org, error = _permiso(request)
    if error:
        return error
    s = TableroEntrada(data=request.data)
    s.is_valid(raise_exception=True)
    if Responsabilidad.objects.filter(organizacion=org, nombre__iexact=s.validated_data["nombre"]).exists():
        return Response({"nombre": ["Ya existe esa responsabilidad."]}, status=400)
    r = s.save(organizacion=org)
    return Response({"id": r.id, "nombre": r.nombre}, status=201)


def _cerrar(obligaciones, motivo):
    from empresas.models import Empresa

    ids = Tarea.objects.filter(obligacion__in=obligaciones).values_list("empresa_id", flat=True).distinct()
    return sum(len(S.cerrar_no_procedentes(e, obligaciones, motivo)) for e in Empresa.objects.filter(pk__in=ids))


@api_view(["PATCH"])
@permission_classes(PERMISOS)
def tablero(request, pk):
    org, error = _permiso(request)
    if error:
        return error
    r = Responsabilidad.objects.filter(organizacion=org, pk=pk).first()
    if r is None:
        raise NotFound("Responsabilidad no encontrada.")
    s = TableroEntrada(r, data=request.data, partial=True)
    s.is_valid(raise_exception=True)
    with transaction.atomic():
        s.save()
        cerradas = 0
        if s.validated_data.get("activa") is False and request.data.get("cerrar_abiertas"):
            cerradas = _cerrar(list(r.obligaciones.all()), "No procede: se desactivó la responsabilidad")
    return Response({"id": r.id, "activa": r.activa, "tareas_no_aplica": cerradas})


@api_view(["POST"])
@permission_classes(PERMISOS)
def obligaciones(request):
    org, error = _permiso(request)
    if error:
        return error
    s = ObligacionEntrada(data=request.data)
    s.is_valid(raise_exception=True)
    r = s.validated_data["responsabilidad"]
    if r.organizacion_id != org.id:
        return Response({"responsabilidad": ["No es de su firma."]}, status=400)
    if r.obligaciones.filter(nombre__iexact=s.validated_data["nombre"]).exists():
        return Response({"nombre": ["Ya existe en esa responsabilidad."]}, status=400)
    o = s.save()
    return Response(_obligacion_json(o), status=201)


@api_view(["PATCH"])
@permission_classes(PERMISOS)
def obligacion(request, pk):
    org, error = _permiso(request)
    if error:
        return error
    o = Obligacion.objects.filter(responsabilidad__organizacion=org, pk=pk).select_related("responsabilidad").first()
    if o is None:
        raise NotFound("Obligación no encontrada.")
    s = ObligacionEntrada(o, data=request.data, partial=True)
    s.is_valid(raise_exception=True)
    nueva = s.validated_data.get("responsabilidad")
    if nueva is not None and nueva.organizacion_id != org.id:
        return Response({"responsabilidad": ["No es de su firma."]}, status=400)
    with transaction.atomic():
        s.save()
        cerradas = 0
        if s.validated_data.get("activa") is False and request.data.get("cerrar_abiertas"):
            cerradas = _cerrar([o], "No procede: se desactivó la obligación")
    return Response({**_obligacion_json(o), "tareas_no_aplica": cerradas})
