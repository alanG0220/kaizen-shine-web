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
    radian = serializers.SerializerMethodField()

    def get_radian(self, d):
        """Eventos RADIAN vigentes (enviados o en cola) de la factura, para mostrarlos en la bandeja."""
        return sorted({e.tipo for e in d.eventos_radian.all() if e.estado not in ("REC", "ERR")})

    class Meta:
        model = Documento
        fields = [
            "id", "cufe", "tipo", "prefijo", "numero", "fecha", "tercero_nit", "tercero_nombre",
            "subtotal", "iva", "inc", "retenciones_informadas", "total", "tiene_xml",
            "en_listado_dian", "estado", "estado_nombre", "motivo_pendiente", "lineas", "forma_pago", "radian",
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
    queryset = Documento.objects.select_related("tercero").prefetch_related("lineas", "eventos_radian")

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


MAX_SINCRONIZACIONES_DIA = 4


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
    from django.utils import timezone

    hechas = SincronizacionDIAN.objects.filter(empresa=empresa, estado="OK", origen="TOK",
                                               iniciada__date=timezone.localdate()).count()
    if hechas >= MAX_SINCRONIZACIONES_DIA:
        return Response({"error": f"Ya se hicieron {hechas} sincronizaciones hoy para esta empresa: es el máximo diario "
                                  "para no saturar el portal de la DIAN. Si necesita más, suba el listado en «Cargar archivos»."},
                        status=429)
    sinc = SincronizacionDIAN.objects.create(
        empresa=empresa, usuario=request.user, desde=e.validated_data["desde"], hasta=e.validated_data["hasta"]
    )
    registrar(request.user, Evento.Accion.CARGAR, empresa=empresa, cantidad=0,
              detalle=f"Sincronización DIAN {sinc.desde} a {sinc.hasta}")
    lanzar(sinc, e.validated_data["token"])
    sinc.refresh_from_db()
    return Response(SincronizacionSerializer(sinc).data, status=202)


class TraerXmlEntrada(serializers.Serializer):
    desde = serializers.DateField()
    hasta = serializers.DateField()


@api_view(["GET", "POST"])
@permission_classes([ConEmpresaActiva, ConModulo(CONTABILIDAD)])
def traer_xml_certificado(request):
    """
    GET: si la empresa tiene certificado y cuántos documentos del listado esperan su XML.
    POST {desde, hasta}: descarga con el certificado (servicio web oficial de la DIAN) el XML de los recibidos sin XML.
    """
    from .dian import certificado as C

    empresa = empresa_activa(request)
    if request.method == "GET":
        try:
            C.certificado_de(empresa)
            estado = {"certificado": True, "mensaje": ""}
        except Exception as e:  # noqa: BLE001
            estado = {"certificado": False, "mensaje": str(e) if isinstance(e, C.SinCertificado) else "El certificado no se pudo abrir."}
        estado["sin_xml"] = Documento.objects.filter(empresa=empresa, tiene_xml=False).count()
        return Response(estado)
    e = TraerXmlEntrada(data=request.data)
    e.is_valid(raise_exception=True)
    if SincronizacionDIAN.objects.filter(empresa=empresa, estado__in=["PEN", "EJE"]).exists():
        return Response({"error": "Ya hay una sincronización en curso para esta empresa."}, status=409)
    try:
        C.certificado_de(empresa)
    except C.SinCertificado as err:
        return Response({"error": str(err)}, status=400)
    sinc = SincronizacionDIAN.objects.create(empresa=empresa, usuario=request.user, origen=SincronizacionDIAN.Origen.CERTIFICADO,
                                             desde=e.validated_data["desde"], hasta=e.validated_data["hasta"])
    registrar(request.user, Evento.Accion.CARGAR, empresa=empresa, cantidad=0,
              detalle=f"XML con certificado {sinc.desde} a {sinc.hasta}")
    C.lanzar(sinc)
    sinc.refresh_from_db()
    return Response(SincronizacionSerializer(sinc).data, status=202)


# ====================================================================== causación y bandeja de revisión
def _puede(request, empresa, *roles):
    from empresas.tenancy import rol_en

    return rol_en(request, empresa) in roles


def _causacion_json(c):
    from .causacion import totales

    if c is None:
        return None
    t = totales(c)
    return {
        "version": c.version, "origen": c.origen, "origen_nombre": c.get_origen_display(), "confianza": c.confianza,
        "motivo": c.motivo, "concepto_retencion": c.concepto_retencion, "completa": c.completa,
        "avisos": [a for a in c.avisos.splitlines() if a],
        "debitos": t.debitos, "creditos": t.creditos, "cuadra": t.cuadra,
        "movimientos": [
            {"id": m.id, "clase": m.clase, "cuenta_id": m.cuenta_id,
             "cuenta": f"{m.cuenta.codigo} {m.cuenta.nombre}" if m.cuenta_id else None,
             "descripcion": m.descripcion, "centro_costo": m.centro_costo,
             "debito": m.debito, "credito": m.credito, "motivo": m.motivo}
            for m in c.movimientos.select_related("cuenta")
        ],
    }


def _documento(request, pk):
    from rest_framework.exceptions import NotFound

    d = Documento.objects.filter(empresa=empresa_activa(request), pk=pk).select_related("tercero").first()
    if d is None:
        raise NotFound("Documento no encontrado")
    return d


class CausarEntrada(serializers.Serializer):
    concepto = serializers.CharField(required=False, allow_blank=True, max_length=60)
    cuentas_por_linea = serializers.DictField(child=serializers.IntegerField(), required=False)


@api_view(["GET", "POST"])
@permission_classes([ConEmpresaActiva, ConModulo(CONTABILIDAD)])
def causacion(request, pk):
    """GET: causación vigente del documento. POST: volver a causar (opcional: concepto y cuentas por línea)."""
    from .causacion import NoSePuedeAprobar, causar, vigente

    d = _documento(request, pk)
    if request.method == "GET":
        registrar(request.user, Evento.Accion.VER, d.empresa, d)
        return Response({"documento": DocumentoSerializer(d).data, "causacion": _causacion_json(vigente(d))})
    if not _puede(request, d.empresa, "ADM", "CON", "AUX"):
        return Response({"error": "No tiene permiso para causar"}, status=403)
    e = CausarEntrada(data=request.data)
    e.is_valid(raise_exception=True)
    cuentas = {int(k): v for k, v in e.validated_data.get("cuentas_por_linea", {}).items()}
    try:
        c = causar(d, request.user, e.validated_data.get("concepto") or None, cuentas)
    except NoSePuedeAprobar as err:
        return Response({"error": str(err)}, status=400)
    d.refresh_from_db()
    return Response({"documento": DocumentoSerializer(d).data, "causacion": _causacion_json(c)})


class AprobarEntrada(serializers.Serializer):
    cambios = serializers.DictField(child=serializers.IntegerField(), required=False)
    solo_revisar = serializers.BooleanField(default=False)


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(CONTABILIDAD)])
def aprobar_documento(request, pk):
    """
    Aprueba la causación vigente (contador o administrador). El auxiliar solo puede
    corregir y marcarla revisada (solo_revisar=true) para que el contador la apruebe.
    """
    from .causacion import NoSePuedeAprobar, aprobar

    d = _documento(request, pk)
    e = AprobarEntrada(data=request.data)
    e.is_valid(raise_exception=True)
    solo = e.validated_data["solo_revisar"]
    if not _puede(request, d.empresa, *(("ADM", "CON", "AUX") if solo else ("ADM", "CON"))):
        return Response({"error": "Solo el contador o un administrador aprueba; el auxiliar marca revisado."}, status=403)
    try:
        c = aprobar(d, request.user, {int(k): v for k, v in e.validated_data.get("cambios", {}).items()}, solo)
    except NoSePuedeAprobar as err:
        return Response({"error": str(err)}, status=400)
    d.refresh_from_db()
    return Response({"documento": DocumentoSerializer(d).data, "causacion": _causacion_json(c)})


class LoteEntrada(serializers.Serializer):
    ids = serializers.ListField(child=serializers.IntegerField(), min_length=1, max_length=500)


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(CONTABILIDAD)])
def aprobar_lote(request):
    """Aprueba en lote las causaciones completas; devuelve las que no se pudieron con su motivo."""
    from .causacion import aprobar_lote as aprobar_varios

    empresa = empresa_activa(request)
    if not _puede(request, empresa, "ADM", "CON"):
        return Response({"error": "Solo el contador o un administrador aprueba"}, status=403)
    e = LoteEntrada(data=request.data)
    e.is_valid(raise_exception=True)
    aprobados, errores = aprobar_varios(empresa, e.validated_data["ids"], request.user)
    return Response({"aprobados": aprobados, "errores": errores})


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(CONTABILIDAD)])
def causar_pendientes(request):
    """Causa todos los documentos importados de la empresa activa."""
    from .causacion import causar_pendientes as causar_todos

    empresa = empresa_activa(request)
    if not _puede(request, empresa, "ADM", "CON", "AUX"):
        return Response({"error": "No tiene permiso para causar"}, status=403)
    return Response(causar_todos(empresa, request.user))


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(CONTABILIDAD)])
def cuentas(request):
    """Cuentas del plan de la empresa activa que aceptan movimiento (para elegir en la bandeja)."""
    from empresas.models import CuentaPUC

    # Subcuentas (6) y auxiliares (8) que aceptan movimiento, todas: el plan completo cabe (unas 2.600)
    qs = CuentaPUC.objects.filter(empresa=empresa_activa(request), movimiento=True, activa=True,
                                  codigo__regex=r"^\d{6,}$").order_by("codigo")
    if request.query_params.get("buscar"):
        b = request.query_params["buscar"]
        qs = qs.filter(Q(codigo__startswith=b) | Q(nombre__icontains=b))
    return Response([{"id": c.id, "codigo": c.codigo, "nombre": c.nombre} for c in qs[:5000]])
