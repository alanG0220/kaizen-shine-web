from empresas.modulos import CATALOGO as CATALOGO_MODULOS, CONTABILIDAD, ConModulo, activos as modulos_activos
from django.db.models import Q
from rest_framework import serializers, viewsets
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from actividad.models import Evento, registrar
from empresas.models import Acceso, Empresa, empresas_de, es_admin_org, es_cliente, es_plataforma, organizacion_de
from empresas.tenancy import ConEmpresaActiva, PorEmpresaMixin, empresa_activa
from terceros.models import Tercero

from .importador import importar
from .models import Documento, LineaDocumento, SincronizacionDIAN


class EmpresaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Empresa
        fields = ["id", "nit", "razon_social", "programa_contable", "es_plantilla"]


class LineaSerializer(serializers.ModelSerializer):
    class Meta:
        model = LineaDocumento
        fields = ["orden", "descripcion", "cantidad", "base", "iva", "tarifa_iva", "inc"]


class DocumentoSerializer(serializers.ModelSerializer):
    tercero_nit = serializers.CharField(source="tercero.nit", default="")
    tercero_nombre = serializers.CharField(source="tercero.nombre", default="")
    estado_nombre = serializers.CharField(source="get_estado_display")
    lineas = LineaSerializer(many=True, read_only=True)

    class Meta:
        model = Documento
        fields = [
            "id", "cufe", "tipo", "prefijo", "numero", "fecha", "tercero_nit", "tercero_nombre",
            "subtotal", "iva", "inc", "retenciones_informadas", "total", "tiene_xml",
            "en_listado_dian", "estado", "estado_nombre", "motivo_pendiente", "lineas",
        ]


class TerceroSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tercero
        fields = ["id", "nit", "dv", "nombre", "responsabilidades", "ciiu", "municipio"]


@api_view(["GET"])
def yo(request):
    """Datos del usuario y las empresas que puede seleccionar (no requiere empresa activa)."""
    u = request.user
    admin = es_plataforma(u) or es_admin_org(u)
    org = organizacion_de(u)
    roles = {a.empresa_id: a.get_rol_display() for a in Acceso.objects.filter(usuario=u)}
    return Response(
        {
            "usuario": u.get_username(),
            "nombre": u.get_full_name() or u.get_username(),
            "organizacion": org.nombre if org else None,
            "plataforma": es_plataforma(u),
            "administrador": admin,
            "cliente": es_cliente(u),
            # El selector de empresas es solo para el personal de la firma (Kaizen)
            "selector": not es_cliente(u),
            "catalogo_modulos": [{"codigo": m.codigo, "nombre": m.nombre} for m in CATALOGO_MODULOS],
            "empresas": [
                {**EmpresaSerializer(e).data, "modulos": sorted(modulos_activos(e)),
                 "rol": "Administrador" if admin else ("Cliente" if es_cliente(u) else roles.get(e.id))}
                for e in empresas_de(u).filter(activa=True).order_by("es_plantilla", "razon_social")
            ],
        }
    )


class DocumentoViewSet(PorEmpresaMixin, viewsets.ReadOnlyModelViewSet):
    permission_classes = [ConEmpresaActiva, ConModulo(CONTABILIDAD)]
    serializer_class = DocumentoSerializer
    queryset = Documento.objects.select_related("tercero").prefetch_related("lineas")

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("estado"):
            qs = qs.filter(estado=p["estado"])
        if p.get("desde"):
            qs = qs.filter(fecha__gte=p["desde"])
        if p.get("hasta"):
            qs = qs.filter(fecha__lte=p["hasta"])
        return qs


class TerceroViewSet(viewsets.ReadOnlyModelViewSet):
    """Los terceros son globales, pero cada empresa solo ve los que tienen documentos o reglas con ella."""

    serializer_class = TerceroSerializer
    permission_classes = [ConEmpresaActiva]

    def get_queryset(self):
        e = empresa_activa(self.request)
        return Tercero.objects.filter(Q(documento__empresa=e) | Q(reglas__empresa=e)).distinct()


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(CONTABILIDAD)])
@parser_classes([MultiPartParser])
def cargar(request):
    """Sube el ZIP de XML y/o el listado Excel de la DIAN a la empresa activa."""
    empresa = empresa_activa(request)
    if empresa.es_plantilla:
        return Response({"error": "Una plantilla no recibe documentos"}, status=400)
    zip_f = request.FILES.get("zip")
    listado_f = request.FILES.get("listado")
    if not zip_f and not listado_f:
        return Response({"error": "Envíe el ZIP de XML, el listado DIAN o ambos"}, status=400)
    r = importar(
        empresa,
        zip_bytes=zip_f.read() if zip_f else None,
        listado_bytes=listado_f.read() if listado_f else None,
    )
    registrar(
        request.user, Evento.Accion.CARGAR, empresa=empresa, cantidad=r.nuevos,
        detalle=f"nuevos {r.nuevos}, repetidos {r.repetidos}, sin XML {r.pendientes_sin_xml}, errores {len(r.errores)}",
    )
    return Response(r.__dict__)


class SincronizarEntrada(serializers.Serializer):
    token = serializers.CharField(write_only=True, trim_whitespace=True, min_length=8, max_length=500)
    desde = serializers.DateField()
    hasta = serializers.DateField()

    def validate(self, d):
        if d["hasta"] < d["desde"]:
            raise serializers.ValidationError("La fecha final es anterior a la inicial.")
        if (d["hasta"] - d["desde"]).days > 92:
            raise serializers.ValidationError("Sincronice máximo 3 meses por vez.")
        return d


class SincronizacionSerializer(serializers.ModelSerializer):
    estado_nombre = serializers.CharField(source="get_estado_display")
    usuario = serializers.CharField(source="usuario.username")

    class Meta:
        model = SincronizacionDIAN
        exclude = ["empresa"]


@api_view(["GET", "POST"])
@permission_classes([ConEmpresaActiva, ConModulo(CONTABILIDAD)])
def sincronizar_dian(request):
    """
    GET: últimas sincronizaciones de la empresa activa (para ver el avance).
    POST {token, desde, hasta}: lanza una sincronización. El token no se guarda.
    """
    from .dian.sincronizacion import lanzar

    empresa = empresa_activa(request)
    if request.method == "GET":
        qs = SincronizacionDIAN.objects.filter(empresa=empresa).select_related("usuario")[:10]
        return Response(SincronizacionSerializer(qs, many=True).data)
    if empresa.es_plantilla:
        return Response({"error": "Una plantilla no recibe documentos"}, status=400)
    e = SincronizarEntrada(data=request.data)
    if not e.is_valid():
        # Nunca devolver el valor del token en los errores
        return Response({"error": "; ".join(str(m) for v in e.errors.values() for m in v)}, status=400)
    if SincronizacionDIAN.objects.filter(empresa=empresa, estado__in=["PEN", "EJE"]).exists():
        return Response({"error": "Ya hay una sincronización en curso para esta empresa."}, status=409)
    sinc = SincronizacionDIAN.objects.create(
        empresa=empresa, usuario=request.user, desde=e.validated_data["desde"], hasta=e.validated_data["hasta"]
    )
    registrar(request.user, Evento.Accion.CARGAR, empresa=empresa, cantidad=0,
              detalle=f"Sincronización DIAN {sinc.desde} a {sinc.hasta}")
    lanzar(sinc, e.validated_data["token"])
    sinc.refresh_from_db()
    return Response(SincronizacionSerializer(sinc).data, status=202)
