from decimal import Decimal, InvalidOperation

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from empresas import modulos as M
from empresas.models import CuentaPUC, Empresa, Organizacion, es_admin_org, es_plataforma, organizacion_de

from . import servicios as S
from .models import Cobro, ConfiguracionCobro, PrecioModulo


def _kaizen(request):
    if not es_plataforma(request.user):
        raise PermissionDenied("Solo el equipo de Kaizen.")


def _cobro_json(c):
    return {"id": c.id, "organizacion": c.organizacion.nombre, "organizacion_id": c.organizacion_id, "periodo": f"{c.periodo:%Y-%m}",
            "detalle": c.detalle, "valor_base": c.valor_base, "ajuste": c.ajuste, "valor_total": c.valor_total, "vence": c.vence,
            "estado": c.estado, "estado_nombre": c.get_estado_display(), "reporte_cliente": c.reporte_cliente,
            "pagado_en": c.pagado_en, "nota": c.nota, "vencido": c.estado in ("PEN", "REP") and c.vence < timezone.localdate()}


def _config_json(conf, completa=False):
    d = {"llave_breb": conf.llave_breb, "titular": conf.titular, "banco": conf.banco, "qr": conf.qr,
         "dia_corte": conf.dia_corte, "dias_plazo": conf.dias_plazo}
    if completa:
        d.update(empresa_kaizen=conf.empresa_kaizen_id, cuenta_bancos=conf.cuenta_bancos_id,
                 cuenta_bancos_nombre=f"{conf.cuenta_bancos.codigo} {conf.cuenta_bancos.nombre}" if conf.cuenta_bancos_id else "",
                 exentas=list(conf.exentas.values_list("id", flat=True)))
    return d


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def configuracion(request):
    _kaizen(request)
    conf = ConfiguracionCobro.actual()
    if request.method == "PUT":
        d = request.data
        for k in ("llave_breb", "titular", "banco"):
            if k in d:
                setattr(conf, k, str(d[k] or "").strip()[:150])
        if "qr" in d:
            qr = str(d["qr"] or "")
            if qr and (not qr.startswith("data:image/") or len(qr) > 700_000):
                return Response({"error": "El QR debe ser una imagen (PNG o JPG) de menos de 500 KB."}, status=400)
            conf.qr = qr
        for k, minimo, maximo in (("dia_corte", 1, 28), ("dias_plazo", 1, 30)):
            if k in d:
                try:
                    v = int(d[k])
                except (TypeError, ValueError):
                    return Response({k: ["Número no válido."]}, status=400)
                if not minimo <= v <= maximo:
                    return Response({k: [f"Entre {minimo} y {maximo}."]}, status=400)
                setattr(conf, k, v)
        if "empresa_kaizen" in d:
            conf.empresa_kaizen = Empresa.objects.filter(pk=d["empresa_kaizen"]).first() if d["empresa_kaizen"] else None
        if "cuenta_bancos" in d:
            c = CuentaPUC.objects.filter(pk=d["cuenta_bancos"], empresa=conf.empresa_kaizen,
                                         codigo__regex=r"^11(10|20)").first() if d["cuenta_bancos"] else None
            if d["cuenta_bancos"] and c is None:
                return Response({"error": "La cuenta debe ser de bancos (1110 o 1120) de la empresa Kaizen BG."}, status=400)
            conf.cuenta_bancos = c
        conf.save()
        if "exentas" in d:
            conf.exentas.set(Organizacion.objects.filter(pk__in=d["exentas"] or []))
    bancos = []
    if conf.empresa_kaizen_id:
        bancos = [{"id": c.id, "texto": f"{c.codigo} {c.nombre}"} for c in CuentaPUC.objects.filter(
            empresa=conf.empresa_kaizen, movimiento=True, activa=True, codigo__regex=r"^11(10|20)").order_by("codigo")]
    return Response({**_config_json(conf, completa=True), "bancos": bancos,
                     "empresas": [{"id": e.id, "texto": e.razon_social} for e in Empresa.objects.filter(es_plantilla=False).order_by("razon_social")],
                     "organizaciones": [{"id": o.id, "texto": o.nombre} for o in Organizacion.objects.order_by("nombre")]})


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def precios(request):
    _kaizen(request)
    if request.method == "PUT":
        for p in request.data.get("precios", []):
            if p.get("modulo") not in M.POR_CODIGO:
                continue
            try:
                v = Decimal(str(p.get("valor_mensual") or 0))
            except InvalidOperation:
                return Response({"error": f"Precio no válido para {p.get('modulo')}."}, status=400)
            if v < 0:
                return Response({"error": "El precio no puede ser negativo."}, status=400)
            PrecioModulo.objects.update_or_create(modulo=p["modulo"], defaults={"valor_mensual": v.quantize(Decimal(1))})
    return Response({"precios": S.precios()})


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def cobros(request):
    _kaizen(request)
    if request.method == "POST":
        periodo = S.periodo_desde_texto(request.data.get("periodo")) or timezone.localdate()
        creados = S.generar(periodo)
        return Response({"creados": len(creados)}, status=201)
    S.generar_si_toca()
    qs = Cobro.objects.select_related("organizacion")
    if request.query_params.get("estado"):
        qs = qs.filter(estado=request.query_params["estado"])
    if request.query_params.get("periodo"):
        p = S.periodo_desde_texto(request.query_params["periodo"])
        if p:
            qs = qs.filter(periodo=p)
    lista = [_cobro_json(c) for c in qs[:500]]
    abiertos = [c for c in lista if c["estado"] in ("PEN", "REP")]
    return Response({"cobros": lista, "por_cobrar": sum((c["valor_total"] for c in abiertos), Decimal(0)),
                     "vencidos": sum(1 for c in abiertos if c["vencido"]), "reportados": sum(1 for c in lista if c["estado"] == "REP")})


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def cobro(request, pk):
    """Kaizen marca un pago (cuando no llegó por el extracto) o anula un cobro."""
    _kaizen(request)
    c = Cobro.objects.filter(pk=pk).select_related("organizacion").first()
    if c is None:
        raise NotFound()
    estado = request.data.get("estado")
    if estado == Cobro.Estado.PAGADO:
        c.estado, c.pagado_en = estado, timezone.localdate()
    elif estado == Cobro.Estado.ANULADO:
        if c.estado == Cobro.Estado.PAGADO:
            return Response({"error": "Un cobro pagado no se anula."}, status=400)
        c.estado = estado
    elif estado == Cobro.Estado.PENDIENTE:
        c.estado, c.pagado_en, c.linea_extracto = estado, None, None
    else:
        return Response({"error": "Estado no válido."}, status=400)
    c.nota = str(request.data.get("nota", c.nota))[:300]
    c.actualizado_por = request.user
    c.save()
    return Response(_cobro_json(c))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def mios(request):
    """La suscripción de la organización del usuario: lo que debe, cómo pagar y el historial."""
    org = organizacion_de(request.user)
    if org is None or not (es_admin_org(request.user) or es_plataforma(request.user)):
        raise PermissionDenied("La suscripción la ve el administrador de la organización.")
    S.generar_si_toca()
    conf = ConfiguracionCobro.actual()
    lista = [_cobro_json(c) for c in Cobro.objects.filter(organizacion=org).exclude(estado=Cobro.Estado.ANULADO)[:24]]
    hoy = timezone.localdate()
    return Response({"organizacion": org.nombre, "pago": _config_json(conf), "cobros": lista,
                     "abiertos": [c for c in lista if c["estado"] in ("PEN", "REP")],
                     "proximo": S.detalle(org, hoy), "exenta": conf.exentas.filter(pk=org.pk).exists()})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def reportar(request, pk):
    org = organizacion_de(request.user)
    c = Cobro.objects.filter(pk=pk, organizacion=org).first() if org else None
    if c is None or not es_admin_org(request.user):
        raise NotFound()
    if c.estado != Cobro.Estado.PENDIENTE:
        return Response({"error": "Este cobro no está pendiente."}, status=400)
    c.estado = Cobro.Estado.REPORTADO
    c.reporte_cliente = str(request.data.get("referencia") or "Pagué con la llave Bre-B")[:300]
    c.save()
    return Response(_cobro_json(c))
