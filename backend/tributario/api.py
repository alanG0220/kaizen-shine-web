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


# --------------------------------------------------------------------------- tablas de tarifas (globales)
from .models import ConceptoRetencion, TablaTarifas, TarifaICA, TarifaImpuesto  # noqa: E402
from .servicios import nueva_version, validar  # noqa: E402


def _tabla_json(t, detalle=False):
    d = {"id": t.id, "nombre": t.nombre, "alcance": t.alcance, "alcance_nombre": t.get_alcance_display(),
         "municipio": t.municipio.nombre if t.municipio_id else "", "vigente_desde": t.vigente_desde,
         "vigente_hasta": t.vigente_hasta, "norma": t.norma, "uvt": t.uvt, "estado": t.estado,
         "estado_nombre": t.get_estado_display(), "validada_en": t.validada_en,
         "validada_por": t.validada_por.get_username() if t.validada_por_id else ""}
    if detalle:
        d["conceptos"] = [{"id": c.id, "codigo": c.codigo, "nombre": c.nombre, "tipo": c.get_tipo_display(),
                           "base_minima_uvt": c.base_minima_uvt, "tarifa_declarante": c.tarifa_declarante,
                           "tarifa_no_declarante": c.tarifa_no_declarante, "cuenta_puc": c.cuenta_puc}
                          for c in t.conceptos.all().order_by("codigo")]
        d["ica"] = [{"id": x.id, "codigo_actividad": x.codigo_actividad, "descripcion": x.descripcion,
                     "tipo": x.get_tipo_display(), "tarifa_por_mil": x.tarifa_por_mil} for x in t.tarifas_ica.all()]
        d["impuestos"] = [{"id": x.id, "impuesto": x.impuesto, "tarifa": x.tarifa, "nombre": x.nombre, "norma": x.norma}
                          for x in t.tarifas_impuesto.all()]
    return d


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def tablas(request):
    if not _puede_ver(request):
        return Response({"error": "Solo administradores y contadores."}, status=403)
    return Response({"tablas": [_tabla_json(t) for t in TablaTarifas.objects.select_related("municipio", "validada_por")],
                     "edita": es_plataforma(request.user)})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def tabla(request, pk):
    if not _puede_ver(request):
        return Response({"error": "Solo administradores y contadores."}, status=403)
    t = TablaTarifas.objects.filter(pk=pk).select_related("municipio", "validada_por").first()
    if t is None:
        raise NotFound("Tabla no encontrada.")
    return Response(_tabla_json(t, detalle=True))


def _tabla_editable(request, pk):
    if not es_plataforma(request.user):
        return None, Response({"error": "Las tablas de tarifas son de todas las empresas: las cambia Kaizen."}, status=403)
    t = TablaTarifas.objects.filter(pk=pk).first()
    if t is None:
        raise NotFound("Tabla no encontrada.")
    return t, None


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def tabla_validar(request, pk):
    from django.core.exceptions import ValidationError

    t, error = _tabla_editable(request, pk)
    if error:
        return error
    if t.estado == TablaTarifas.Estado.VALIDADA:
        return Response({"error": "La tabla ya está validada."}, status=400)
    try:
        validar(t, request.user)
    except ValidationError as e:
        return Response({"error": " ".join(e.messages)}, status=400)
    return Response(_tabla_json(t, detalle=True))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def tabla_nueva_version(request, pk):
    t, error = _tabla_editable(request, pk)
    if error:
        return error
    d = request.data
    try:
        desde = date.fromisoformat(str(d.get("vigente_desde")))
    except ValueError:
        return Response({"error": "Indique desde qué fecha rige la nueva versión."}, status=400)
    if desde <= t.vigente_desde:
        return Response({"error": "La nueva versión debe empezar después de la actual."}, status=400)
    if not str(d.get("norma", "")).strip():
        return Response({"error": "Indique la norma que la soporta."}, status=400)
    nueva = nueva_version(t, desde, str(d.get("nombre") or f"{t.nombre} (desde {desde:%d/%m/%Y})")[:150],
                          str(d["norma"])[:300], uvt=d.get("uvt") or None)
    return Response(_tabla_json(nueva, detalle=True), status=201)


EDITABLES = {"concepto": (ConceptoRetencion, ("base_minima_uvt", "tarifa_declarante", "tarifa_no_declarante")),
             "ica": (TarifaICA, ("tarifa_por_mil",)), "impuesto": (TarifaImpuesto, ("tarifa", "nombre", "norma"))}


@api_view(["PATCH", "DELETE", "POST"])
@permission_classes([IsAuthenticated])
def tabla_fila(request, pk, tipo, fila=None):
    """Cambia una tarifa de una tabla en BORRADOR (las validadas no se tocan: se crea una nueva versión)."""
    from decimal import Decimal, InvalidOperation

    t, error = _tabla_editable(request, pk)
    if error:
        return error
    if t.estado != TablaTarifas.Estado.BORRADOR:
        return Response({"error": "La tabla está validada: cree una nueva versión para cambiar tarifas."}, status=400)
    if tipo not in EDITABLES:
        raise NotFound()
    modelo, campos = EDITABLES[tipo]
    if request.method == "POST":
        if tipo != "impuesto":
            return Response({"error": "Solo se agregan tarifas de IVA o impoconsumo."}, status=400)
        try:
            x = TarifaImpuesto.objects.create(tabla=t, impuesto=request.data["impuesto"], tarifa=Decimal(str(request.data["tarifa"])),
                                              nombre=str(request.data.get("nombre", ""))[:120], norma=str(request.data.get("norma", ""))[:200])
        except (KeyError, InvalidOperation, ValueError):
            return Response({"error": "Indique el impuesto (IVA o INC), la tarifa y el nombre."}, status=400)
        except Exception:  # noqa: BLE001 — tarifa repetida
            return Response({"error": "Esa tarifa ya está en la tabla."}, status=400)
        return Response({"id": x.id}, status=201)
    obj = modelo.objects.filter(pk=fila, tabla=t).first()
    if obj is None:
        raise NotFound()
    if request.method == "DELETE":
        if tipo != "impuesto":
            return Response({"error": "Los conceptos de retención y de ICA no se borran: ponga la tarifa en cero."}, status=400)
        obj.delete()
        return Response(status=204)
    for c in campos:
        if c in request.data:
            v = request.data[c]
            if c not in ("nombre", "norma"):
                try:
                    v = Decimal(str(v))
                except InvalidOperation:
                    return Response({c: ["Valor no válido."]}, status=400)
                if v < 0:
                    return Response({c: ["No puede ser negativo."]}, status=400)
            setattr(obj, c, v)
    obj.save()
    return Response({"ok": True})
