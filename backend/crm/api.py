from datetime import date
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from empresas.models import Empresa, es_plataforma
from empresas.modulos import POR_CODIGO

from .models import Actividad, Prospecto

E = Prospecto.Etapa
ABIERTAS = [E.NUEVO, E.CONTACTADO, E.DEMO, E.PROPUESTA, E.NEGOCIACION]


def _solo_kaizen(request):
    if not es_plataforma(request.user):
        raise PermissionDenied("El CRM es del equipo de Kaizen.")


class ActividadSerializer(serializers.ModelSerializer):
    tipo_nombre = serializers.CharField(source="get_tipo_display", read_only=True)
    usuario = serializers.SerializerMethodField()

    def get_usuario(self, a):
        return a.usuario.get_full_name() or a.usuario.get_username() if a.usuario else ""

    class Meta:
        model = Actividad
        fields = ["id", "tipo", "tipo_nombre", "texto", "usuario", "fecha"]


class ProspectoSerializer(serializers.ModelSerializer):
    etapa_nombre = serializers.CharField(source="get_etapa_display", read_only=True)
    origen_nombre = serializers.CharField(source="get_origen_display", read_only=True)
    responsable_nombre = serializers.SerializerMethodField()
    empresa_nombre = serializers.CharField(source="empresa.razon_social", read_only=True, default="")
    vencido = serializers.SerializerMethodField()

    def get_responsable_nombre(self, p):
        return (p.responsable.get_full_name() or p.responsable.get_username()) if p.responsable else ""

    def get_vencido(self, p):
        return bool(p.fecha_proxima and p.fecha_proxima < timezone.localdate() and p.etapa in ABIERTAS)

    def validate_modulos(self, v):
        malos = [m for m in v if m not in POR_CODIGO]
        if malos:
            raise serializers.ValidationError(f"Módulos no reconocidos: {', '.join(malos)}")
        return v

    def validate(self, d):
        etapa = d.get("etapa", getattr(self.instance, "etapa", None))
        motivo = d.get("motivo_perdida", getattr(self.instance, "motivo_perdida", ""))
        if etapa == E.PERDIDO and not motivo:
            raise serializers.ValidationError({"motivo_perdida": ["Indique por qué se perdió: sirve para aprender."]})
        return d

    class Meta:
        model = Prospecto
        fields = ["id", "nombre", "nit", "contacto", "cargo", "telefono", "correo", "ciudad", "sector", "sistema_actual", "origen",
                  "origen_nombre", "modulos", "empresas", "valor_mensual", "etapa", "etapa_nombre", "responsable",
                  "responsable_nombre", "proxima_accion", "fecha_proxima", "motivo_perdida", "notas", "empresa", "empresa_nombre",
                  "vencido", "creado", "actualizado", "cerrado"]
        read_only_fields = ["empresa", "cerrado"]


def _guardar(request, s, anterior=None):
    p = s.save()
    cambios = []
    if anterior != p.etapa:
        if p.etapa in (E.GANADO, E.PERDIDO):
            p.cerrado = timezone.localdate()
        elif anterior in (E.GANADO, E.PERDIDO):
            p.cerrado = None
        if p.etapa == E.GANADO and p.nit and p.empresa_id is None:
            p.empresa = Empresa.objects.filter(nit="".join(ch for ch in p.nit.split("-")[0] if ch.isdigit())).first()
        p.save(update_fields=["cerrado", "empresa"])
        if anterior is not None:
            cambios.append(f"Etapa: {E(anterior).label} → {p.get_etapa_display()}"
                           + (f" ({p.motivo_perdida})" if p.etapa == E.PERDIDO else ""))
    if cambios:
        Actividad.objects.create(prospecto=p, tipo=Actividad.Tipo.ETAPA, texto=" · ".join(cambios), usuario=request.user)
    return p


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def prospectos(request):
    _solo_kaizen(request)
    if request.method == "POST":
        s = ProspectoSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if not s.validated_data.get("responsable"):
            s.validated_data["responsable"] = request.user
        p = _guardar(request, s)
        Actividad.objects.create(prospecto=p, tipo=Actividad.Tipo.NOTA, texto="Prospecto creado.", usuario=request.user)
        return Response(ProspectoSerializer(p).data, status=201)
    qs = Prospecto.objects.select_related("responsable", "empresa")
    q = request.query_params.get("q", "").strip()
    if q:
        qs = qs.filter(Q(nombre__icontains=q) | Q(contacto__icontains=q) | Q(nit__icontains=q) | Q(telefono__icontains=q))
    if request.query_params.get("mios"):
        qs = qs.filter(responsable=request.user)
    if not request.query_params.get("cerrados"):
        hace = timezone.localdate().replace(day=1)
        qs = qs.filter(Q(etapa__in=ABIERTAS) | Q(cerrado__gte=hace))  # ganados y perdidos del mes, para no llenar el tablero
    return Response(ProspectoSerializer(qs[:500], many=True).data)


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def prospecto(request, pk):
    _solo_kaizen(request)
    p = Prospecto.objects.filter(pk=pk).first()
    if p is None:
        raise NotFound("Prospecto no encontrado.")
    if request.method == "DELETE":
        p.delete()
        return Response(status=204)
    if request.method == "PATCH":
        s = ProspectoSerializer(p, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        p = _guardar(request, s, anterior=p.etapa)
    d = ProspectoSerializer(p).data
    d["actividades"] = ActividadSerializer(p.actividades.select_related("usuario")[:100], many=True).data
    return Response(d)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def actividad(request, pk):
    _solo_kaizen(request)
    p = Prospecto.objects.filter(pk=pk).first()
    if p is None:
        raise NotFound("Prospecto no encontrado.")
    s = ActividadSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    if s.validated_data.get("tipo") == Actividad.Tipo.ETAPA:
        return Response({"error": "Los cambios de etapa se registran solos."}, status=400)
    s.save(prospecto=p, usuario=request.user)
    cambios = {k: request.data[k] for k in ("proxima_accion", "fecha_proxima") if k in request.data}
    if cambios:
        ps = ProspectoSerializer(p, data=cambios, partial=True)
        ps.is_valid(raise_exception=True)
        ps.save()
    return Response(s.data, status=201)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def resumen(request):
    """Embudo: cuántos y cuánto valen por etapa, vencidos, conversión y por qué se pierden (últimos 12 meses)."""
    _solo_kaizen(request)
    hoy = timezone.localdate()
    desde = date(hoy.year - 1, hoy.month, 1)
    por_etapa = {r["etapa"]: r for r in Prospecto.objects.values("etapa").annotate(n=Count("id"), valor=Sum("valor_mensual"))}
    cerrados = Prospecto.objects.filter(cerrado__gte=desde)
    ganados = cerrados.filter(etapa=E.GANADO)
    n_cerrados = cerrados.count()
    origenes = {}
    for r in cerrados.values("origen", "etapa").annotate(n=Count("id")):
        o = origenes.setdefault(r["origen"], {"origen": Prospecto.Origen(r["origen"]).label, "ganados": 0, "perdidos": 0})
        o["ganados" if r["etapa"] == E.GANADO else "perdidos"] += r["n"]
    modulos = {}
    for lista in ganados.values_list("modulos", flat=True):
        for m in lista or []:
            modulos[m] = modulos.get(m, 0) + 1
    return Response({
        "etapas": [{"etapa": e.value, "nombre": e.label, "n": por_etapa.get(e.value, {}).get("n", 0),
                    "valor": por_etapa.get(e.value, {}).get("valor") or Decimal(0)} for e in E],
        "abiertos_valor": sum(((por_etapa.get(e, {}).get("valor") or 0) for e in ABIERTAS), Decimal(0)),
        "vencidos": Prospecto.objects.filter(etapa__in=ABIERTAS, fecha_proxima__lt=hoy).count(),
        "sin_proxima": Prospecto.objects.filter(etapa__in=ABIERTAS, fecha_proxima__isnull=True).count(),
        "conversion": round(100 * ganados.count() / n_cerrados, 1) if n_cerrados else None,
        "ganado_mensual_12m": ganados.aggregate(v=Sum("valor_mensual"))["v"] or Decimal(0),
        "origenes": sorted(origenes.values(), key=lambda o: -o["ganados"]),
        "modulos_ganados": sorted(({"modulo": POR_CODIGO[m].nombre if m in POR_CODIGO else m, "n": n} for m, n in modulos.items()),
                                  key=lambda x: -x["n"]),
        "motivos_perdida": list(cerrados.filter(etapa=E.PERDIDO).values("motivo_perdida").annotate(n=Count("id")).order_by("-n")[:8]),
        "catalogo": [{"codigo": m.codigo, "nombre": m.nombre} for m in POR_CODIGO.values()],
        "origen_opciones": [{"codigo": c, "nombre": n} for c, n in Prospecto.Origen.choices],
        "etapa_opciones": [{"codigo": c, "nombre": n} for c, n in E.choices],
    })
