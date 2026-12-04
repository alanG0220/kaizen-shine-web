"""API del libro contable (módulo Contabilidad), siempre sobre la empresa activa."""
from datetime import date
from decimal import Decimal

from django.db.models import Q, Sum
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from empresas.models import CuentaPUC, Sede
from empresas.modulos import CONTABILIDAD, ConModulo
from empresas.tenancy import ConEmpresaActiva, empresa_activa, rol_en
from terceros.models import Tercero

from . import importar as I
from . import origenes
from . import servicios as S
from .models import Clase, Comprobante, Pendiente, Periodo

PERMISOS = [ConEmpresaActiva, ConModulo(CONTABILIDAD)]
LEE = ("ADM", "CON", "AUX")
APRUEBA = ("ADM", "CON")


def _empresa(request, roles=LEE):
    e = empresa_activa(request)
    if rol_en(request, e) not in roles:
        raise PermissionDenied("Esta acción contable es del administrador o el contador." if roles == APRUEBA
                               else "La contabilidad la maneja el equipo contable.")
    return e


def _fecha(valor, defecto):
    try:
        return date.fromisoformat(valor) if valor else defecto
    except ValueError:
        raise serializers.ValidationError({"error": f"Fecha no válida: {valor}"})


def _error(e):
    return Response({"error": str(e)}, status=400)


@api_view(["GET"])
@permission_classes(PERMISOS)
def resumen(request):
    e = _empresa(request)
    hoy = date.today()
    cerrados = Periodo.objects.filter(empresa=e, cerrado=True).order_by("-anio", "-mes")
    return Response({
        "lleva_contabilidad": S.lleva_contabilidad(e),
        "puede_aprobar": rol_en(request, e) in APRUEBA,
        "cuentas": CuentaPUC.objects.filter(empresa=e).count(),
        "comprobantes": Comprobante.objects.filter(empresa=e).count(),
        "pendientes": [{"id": p.id, "origen": p.origen, "descripcion": p.descripcion, "error": p.error, "intentos": p.intentos}
                       for p in Pendiente.objects.filter(empresa=e)],
        "ultimo_cerrado": f"{cerrados[0].mes:02d}/{cerrados[0].anio}" if cerrados else None,
        "meses": [{"anio": p.anio, "mes": p.mes, "cerrado": p.cerrado} for p in Periodo.objects.filter(empresa=e)[:24]],
        "clases": [{"id": v, "nombre": n} for v, n in Clase.choices],
        "hoy": hoy,
    })


@api_view(["GET"])
@permission_classes(PERMISOS)
def cuentas(request):
    """Cuentas de movimiento y centros de costo para los formularios (con búsqueda)."""
    e = _empresa(request)
    q = request.query_params.get("q", "").strip()
    qs = CuentaPUC.objects.filter(empresa=e)
    if request.query_params.get("movimiento") == "1":
        qs = qs.filter(movimiento=True, activa=True)
    if q:
        qs = qs.filter(Q(codigo__startswith=q) | Q(nombre__icontains=q))
    return Response({"cuentas": [{"id": c.id, "codigo": c.codigo, "nombre": c.nombre, "movimiento": c.movimiento} for c in qs[:300]],
                     "centros": [{"id": s.id, "nombre": f"{s.centro_costo} {s.nombre}"} for s in Sede.objects.filter(empresa=e)]})


@api_view(["GET"])
@permission_classes(PERMISOS)
def terceros(request):
    _empresa(request)
    q = request.query_params.get("q", "").strip()
    if len(q) < 2:
        return Response([])
    qs = Tercero.objects.filter(Q(nit__startswith=q) | Q(nombre__icontains=q))[:20]
    return Response([{"id": t.id, "nit": t.nit, "nombre": t.nombre} for t in qs])


# --------------------------------------------------------------------------- comprobantes
def _comprobante_corto(c):
    return {"id": c.id, "clase": c.clase, "clase_nombre": c.get_clase_display(), "numero": c.numero, "fecha": c.fecha,
            "descripcion": c.descripcion, "estado": c.estado, "origen": c.origen,
            "total": c.total if hasattr(c, "total") else None}


class LineaEntrada(serializers.Serializer):
    cuenta = serializers.IntegerField()
    tercero = serializers.IntegerField(required=False, allow_null=True)
    centro_costo = serializers.IntegerField(required=False, allow_null=True)
    descripcion = serializers.CharField(max_length=300, required=False, allow_blank=True)
    debito = serializers.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"), min_value=0)
    credito = serializers.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"), min_value=0)
    documento = serializers.CharField(max_length=40, required=False, allow_blank=True)
    vence = serializers.DateField(required=False, allow_null=True)


class ComprobanteEntrada(serializers.Serializer):
    fecha = serializers.DateField()
    descripcion = serializers.CharField(max_length=300)
    lineas = LineaEntrada(many=True)


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def comprobantes(request):
    e = _empresa(request)
    if request.method == "POST":
        s = ComprobanteEntrada(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        cuentas = {c.id: c for c in CuentaPUC.objects.filter(empresa=e, pk__in=[l["cuenta"] for l in d["lineas"]])}
        centros = {x.id: x for x in Sede.objects.filter(empresa=e)}
        lineas = []
        for l in d["lineas"]:
            if l["cuenta"] not in cuentas:
                return _error("Hay una cuenta que no es de esta empresa.")
            if l.get("centro_costo") and l["centro_costo"] not in centros:
                return _error("Hay un centro de costo que no es de esta empresa.")
            lineas.append(S.Linea(cuenta=cuentas[l["cuenta"]], debito=l["debito"], credito=l["credito"],
                                  descripcion=l.get("descripcion", ""),
                                  tercero=Tercero.objects.filter(pk=l["tercero"]).first() if l.get("tercero") else None,
                                  centro_costo=centros.get(l.get("centro_costo")),
                                  documento=l.get("documento", ""), vence=l.get("vence")))
        try:
            c = S.contabilizar(e, d["fecha"], Clase.MANUAL, lineas, d["descripcion"], usuario=request.user)
        except S.ErrorContable as err:
            return _error(err)
        return Response(_detalle(c), status=201)
    desde = _fecha(request.query_params.get("desde"), date.today().replace(day=1))
    hasta = _fecha(request.query_params.get("hasta"), date.today())
    qs = Comprobante.objects.filter(empresa=e, fecha__gte=desde, fecha__lte=hasta).annotate(total=Sum("movimientos__debito"))
    if request.query_params.get("clase"):
        qs = qs.filter(clase=request.query_params["clase"])
    if request.query_params.get("q"):
        qs = qs.filter(S.q_texto(request.query_params["q"])).distinct()
    return Response([_comprobante_corto(c) for c in qs.order_by("-fecha", "-id")[:500]])


def _detalle(c):
    movs = list(c.movimientos.select_related("cuenta", "tercero", "centro_costo"))
    return {**_comprobante_corto(c), "motivo_anulacion": c.motivo_anulacion,
            "anula": c.anula_id and {"id": c.anula_id, "texto": str(c.anula)},
            "anulado_por": getattr(c, "anulado_por", None) and {"id": c.anulado_por.id, "texto": str(c.anulado_por)},
            "creado_por": c.creado_por.get_username() if c.creado_por else "Sistema",
            "movimientos": [{"cuenta": f"{m.cuenta.codigo} {m.cuenta.nombre}", "tercero": m.tercero and f"{m.tercero.nit} {m.tercero.nombre}",
                             "centro_costo": m.centro_costo and m.centro_costo.centro_costo, "descripcion": m.descripcion,
                             "debito": m.debito, "credito": m.credito, "documento": m.documento, "vence": m.vence} for m in movs],
            "debitos": sum(m.debito for m in movs), "creditos": sum(m.credito for m in movs)}


@api_view(["GET"])
@permission_classes(PERMISOS)
def comprobante(request, pk):
    e = _empresa(request)
    c = Comprobante.objects.filter(empresa=e, pk=pk).first()
    if c is None:
        raise NotFound("Comprobante no encontrado.")
    return Response(_detalle(c))


@api_view(["POST"])
@permission_classes(PERMISOS)
def anular(request, pk):
    e = _empresa(request, APRUEBA)
    c = Comprobante.objects.filter(empresa=e, pk=pk).first()
    if c is None:
        raise NotFound("Comprobante no encontrado.")
    try:
        reverso = S.anular(c, request.data.get("motivo", ""), request.user,
                           _fecha(request.data.get("fecha"), None))
    except S.ErrorContable as err:
        return _error(err)
    return Response(_detalle(Comprobante.objects.get(pk=reverso.pk)))


# --------------------------------------------------------------------------- periodos y pendientes
@api_view(["POST"])
@permission_classes(PERMISOS)
def periodo(request):
    """{anio, mes, cerrar: true|false}. Reabrir solo el administrador."""
    e = _empresa(request, APRUEBA)
    cerrar = bool(request.data.get("cerrar", True))
    if not cerrar and rol_en(request, e) != "ADM":
        raise PermissionDenied("Solo el administrador reabre un mes cerrado.")
    try:
        anio, mes = int(request.data["anio"]), int(request.data["mes"])
        assert 1 <= mes <= 12
        p = S.cerrar_mes(e, anio, mes, request.user, cerrar)
    except (KeyError, ValueError, AssertionError):
        return _error("Indique el año y el mes.")
    except S.ErrorContable as err:
        return _error(err)
    return Response({"anio": p.anio, "mes": p.mes, "cerrado": p.cerrado})


@api_view(["POST"])
@permission_classes(PERMISOS)
def reintentar(request):
    e = _empresa(request)
    hechos, quedan = origenes.reintentar(e, request.user)
    return Response({"contabilizados": hechos, "pendientes": quedan})


# --------------------------------------------------------------------------- reportes
@api_view(["GET"])
@permission_classes(PERMISOS)
def balance(request):
    e = _empresa(request)
    hoy = date.today()
    desde = _fecha(request.query_params.get("desde"), hoy.replace(month=1, day=1))
    hasta = _fecha(request.query_params.get("hasta"), hoy)
    try:
        nivel = int(request.query_params.get("nivel", 6))
    except ValueError:
        nivel = 6
    tercero = Tercero.objects.filter(pk=request.query_params.get("tercero")).first() if request.query_params.get("tercero") else None
    filas, totales = S.balance_prueba(e, desde, hasta, nivel, tercero)
    return Response({"desde": desde, "hasta": hasta, "nivel": nivel, "filas": filas, "totales": totales,
                     "cuadra": totales["debitos"] == totales["creditos"]})


@api_view(["GET"])
@permission_classes(PERMISOS)
def auxiliar(request):
    e = _empresa(request)
    codigo = request.query_params.get("cuenta", "").strip()
    if not codigo.isdigit():
        return _error("Indique el código de la cuenta (o de un grupo: 11, 1105…).")
    hoy = date.today()
    desde = _fecha(request.query_params.get("desde"), hoy.replace(month=1, day=1))
    hasta = _fecha(request.query_params.get("hasta"), hoy)
    tercero = Tercero.objects.filter(pk=request.query_params.get("tercero")).first() if request.query_params.get("tercero") else None
    inicial, filas, final = S.auxiliar(e, codigo, desde, hasta, tercero)
    return Response({"cuenta": codigo, "desde": desde, "hasta": hasta, "saldo_inicial": inicial, "movimientos": filas,
                     "saldo_final": final, "debitos": sum(f["debito"] for f in filas), "creditos": sum(f["credito"] for f in filas)})


# --------------------------------------------------------------------------- arranque
def _archivo(request):
    f = request.FILES.get("archivo")
    if f is None or not f.name.lower().endswith(".xlsx"):
        raise serializers.ValidationError({"error": "Adjunte un archivo de Excel (.xlsx)."})
    return f


@api_view(["POST"])
@permission_classes(PERMISOS)
def importar_plan(request):
    e = _empresa(request, APRUEBA)
    try:
        return Response(I.plan_de_cuentas(e, _archivo(request)))
    except S.ErrorContable as err:
        return _error(err)


@api_view(["POST"])
@permission_classes(PERMISOS)
def importar_saldos(request):
    e = _empresa(request, APRUEBA)
    fecha = _fecha(request.data.get("fecha"), None)
    if fecha is None:
        return _error("Indique la fecha de corte de los saldos iniciales.")
    try:
        c = I.saldos_iniciales(e, _archivo(request), fecha, request.user)
    except S.ErrorContable as err:
        return _error(err)
    return Response(_detalle(c), status=201)



@api_view(["POST"])
@permission_classes(PERMISOS)
def migrar_wo(request):
    """Migración desde World Office: terceros (Excel), balance de prueba por tercero (PDF) y fecha de corte.
    Sin «registrar» devuelve la vista previa; con «registrar=1» crea terceros, plan de cuentas y saldos iniciales."""
    from .migracion_wo import migrar

    e = _empresa(request, APRUEBA)
    fecha = _fecha(request.data.get("fecha"), None)
    balance = request.FILES.get("balance")
    terceros = request.FILES.get("terceros")
    if fecha is None:
        return _error("Indique la fecha de corte (la del balance de World Office).")
    if balance is None or not balance.name.lower().endswith(".pdf"):
        return _error("Adjunte el balance de prueba por tercero de World Office en PDF.")
    if terceros is not None and not terceros.name.lower().endswith((".xlsx", ".xlsm")):
        return _error("El listado de terceros debe ser el Excel que exporta World Office (.xlsx).")
    if balance.size > 20 * 1024 * 1024:
        return _error("El PDF supera 20 MB.")
    try:
        r = migrar(e, terceros, balance.read(), fecha, registrar=str(request.data.get("registrar", "")) in ("1", "true", "si"),
                   incluir_resultados=str(request.data.get("incluir_resultados", "1")) in ("1", "true", "si"), usuario=request.user)
    except S.ErrorContable as err:
        return _error(err)
    return Response(r, status=201 if r["registrado"] else 200)


@api_view(["GET"])
@permission_classes(PERMISOS)
def cartera(request):
    """Cartera (CXC) o proveedores (CXP) por tercero y documento, con edades de vencimiento a la fecha de corte."""
    e = _empresa(request)
    corte = _fecha(request.query_params.get("corte"), date.today())
    tercero = None
    if request.query_params.get("tercero"):
        tercero = Tercero.objects.filter(pk=request.query_params["tercero"]).first()
    try:
        return Response(S.cartera(e, request.query_params.get("tipo", "CXC").upper(), corte, tercero))
    except S.ErrorContable as err:
        return _error(err)


# --------------------------------------------------------------------------- plan de cuentas
def _cuenta_json(c, con_hijas):
    return {"id": c.id, "codigo": c.codigo, "nombre": c.nombre, "nivel": c.nivel, "movimiento": c.movimiento,
            "activa": c.activa, "estandar": c.codigo in con_hijas["estandar"], "hijas": c.codigo in con_hijas["padres"]}


@api_view(["GET"])
@permission_classes(PERMISOS)
def plan(request):
    """Plan de cuentas completo de la empresa (PUC comercial + auxiliares), con filtros."""
    from empresas.models import CuentaPUCBase

    e = _empresa(request)
    qs = CuentaPUC.objects.filter(empresa=e).order_by("codigo")
    q = request.query_params.get("q", "").strip()
    if q:
        qs = qs.filter(Q(codigo__startswith=q) | Q(nombre__icontains=q))
    if request.query_params.get("estado") == "activas":
        qs = qs.filter(activa=True)
    elif request.query_params.get("estado") == "inactivas":
        qs = qs.filter(activa=False)
    clase = request.query_params.get("clase", "")
    if clase:
        qs = qs.filter(codigo__startswith=clase)
    todos = list(CuentaPUC.objects.filter(empresa=e).values_list("codigo", flat=True))
    padres = {c[:1] if len(c) == 2 else c[:-2] for c in todos if len(c) > 1} | {c[:6] for c in todos if len(c) > 6}
    info = {"estandar": set(CuentaPUCBase.objects.values_list("codigo", flat=True)), "padres": padres}
    filas = list(qs[:3000])
    return Response({"total": len(todos), "tiene_puc": bool(info["estandar"]) and info["estandar"] <= set(todos),
                     "cuentas": [_cuenta_json(c, info) for c in filas], "truncado": len(filas) == 3000})


@api_view(["POST"])
@permission_classes(PERMISOS)
def plan_aplicar(request):
    from empresas.puc import ErrorPUC, aplicar

    e = _empresa(request, APRUEBA)
    try:
        return Response(aplicar(e))
    except ErrorPUC as err:
        return _error(err)


@api_view(["POST"])
@permission_classes(PERMISOS)
def plan_auxiliar(request):
    """Crea una auxiliar de 8 dígitos: {padre: "110505", nombre: "Caja menor sede norte", sufijo?: "02"}."""
    from empresas.puc import ErrorPUC, crear_auxiliar

    e = _empresa(request, APRUEBA)
    try:
        c = crear_auxiliar(e, str(request.data.get("padre", "")), request.data.get("nombre", ""), request.data.get("sufijo") or None)
    except ErrorPUC as err:
        return _error(err)
    return Response({"id": c.id, "codigo": c.codigo, "nombre": c.nombre}, status=201)


@api_view(["POST"])
@permission_classes(PERMISOS)
def plan_activar(request):
    """Activa o desactiva una cuenta (y su rama): {codigo, activa: true|false}."""
    from empresas.puc import ErrorPUC, activar

    e = _empresa(request, APRUEBA)
    try:
        n = activar(e, str(request.data.get("codigo", "")), bool(request.data.get("activa")))
    except ErrorPUC as err:
        return _error(err)
    return Response({"cambiadas": n})
