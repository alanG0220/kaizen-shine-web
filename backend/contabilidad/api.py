"""API del libro contable (módulo Contabilidad), siempre sobre la empresa activa."""
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from empresas.models import CuentaPUC, Sede
from empresas.modulos import CONTABILIDAD, ConModulo
from empresas.tenancy import ConEmpresaActiva, empresa_activa, rol_en
from terceros.models import Tercero

from . import activos as AF
from . import recaudos as R
from . import estados as EF
from . import libros as L
from . import importar as I
from . import origenes
from . import servicios as S
from .models import (ActivoFijo, Clase, Comprobante, CuentaBancariaTercero, FormatoArchivoPago, GrupoActivo, PagoProgramado,
                     Pendiente, Periodo)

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
    if request.query_params.get("movimiento") == "1":  # para registrar: subcuenta (6) o auxiliar (8), nunca la cuenta
        qs = qs.filter(movimiento=True, activa=True, codigo__regex=r"^\d{6,}$")
    if q:
        qs = qs.filter(Q(codigo__startswith=q) | Q(nombre__icontains=q))
    return Response({"cuentas": [{"id": c.id, "codigo": c.codigo, "nombre": c.nombre, "movimiento": c.movimiento} for c in qs[:300]],
                     "centros": [{"id": s.id, "nombre": f"{s.centro_costo} {s.nombre}"} for s in Sede.objects.filter(empresa=e)]})


@api_view(["GET"])
@permission_classes(PERMISOS)
def saldos_cruce(request):
    """Documentos con saldo de un tercero en una cuenta de cartera, para el «documento cruce» del comprobante.
    ?cuenta=<id>&tercero=<id>&corte=AAAA-MM-DD. Responde la naturaleza: CXC (activo) o CXP (pasivo)."""
    e = _empresa(request)
    cuenta = CuentaPUC.objects.filter(empresa=e, pk=request.query_params.get("cuenta")).first()
    tercero = Tercero.objects.filter(pk=request.query_params.get("tercero")).first()
    if cuenta is None:
        return _error("Elija la cuenta.")
    tipo = S.tipo_cartera(cuenta.codigo)
    if tipo is None:
        return Response({"tipo": None, "documentos": []})
    if tercero is None:
        return Response({"tipo": tipo, "documentos": []})
    corte = _fecha(request.query_params.get("corte"), date.today())
    r = S.cartera(e, tipo, corte, tercero=tercero, cuentas=[cuenta.codigo])
    docs = [d for f in r["terceros"] for d in f["documentos"] if d["saldo"] > 0 and d["documento"] != "Sin documento"]
    return Response({"tipo": tipo, "documentos": docs})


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


CLASES_A_MANO = [(Clase.MANUAL, "Comprobante contable"), (Clase.RECIBO, "Recibo de caja"), (Clase.EGRESO, "Comprobante de egreso")]


class ComprobanteEntrada(serializers.Serializer):
    clase = serializers.ChoiceField(choices=CLASES_A_MANO, default=Clase.MANUAL)
    fecha = serializers.DateField()
    descripcion = serializers.CharField(max_length=300)
    lineas = LineaEntrada(many=True)
    pago_programado = serializers.IntegerField(required=False, allow_null=True)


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
            if len(cuentas[l["cuenta"]].codigo) < 6:
                return _error(f"La cuenta {cuentas[l['cuenta']].codigo} es una cuenta principal: registre en una subcuenta "
                              "(6 dígitos) o auxiliar (8). Si no existen, aplique el PUC en «Plan de cuentas».")
            if l.get("centro_costo") and l["centro_costo"] not in centros:
                return _error("Hay un centro de costo que no es de esta empresa.")
            lineas.append(S.Linea(cuenta=cuentas[l["cuenta"]], debito=l["debito"], credito=l["credito"],
                                  descripcion=l.get("descripcion", ""),
                                  tercero=Tercero.objects.filter(pk=l["tercero"]).first() if l.get("tercero") else None,
                                  centro_costo=centros.get(l.get("centro_costo")),
                                  documento=l.get("documento", ""), vence=l.get("vence")))
        # Recibo: entra dinero (débito a caja o bancos). Egreso: sale dinero (crédito a caja o bancos).
        caja = [l for l in lineas if l.cuenta.codigo.startswith("11")]
        if d["clase"] == Clase.RECIBO and not any(l.debito for l in caja):
            return _error("Un recibo de caja debe llevar el débito a una cuenta de caja o bancos (11).")
        if d["clase"] == Clase.EGRESO and not any(l.credito for l in caja):
            return _error("Un comprobante de egreso debe llevar el crédito a una cuenta de caja o bancos (11).")
        pago = None
        if d.get("pago_programado"):
            pago = PagoProgramado.objects.filter(empresa=e, pk=d["pago_programado"]).first()
            if pago is None:
                return _error("El pago programado no es de esta empresa.")
        try:
            with transaction.atomic():
                c = S.contabilizar(e, d["fecha"], d["clase"], lineas, d["descripcion"], usuario=request.user)
                if pago:  # pagado: queda el comprobante y el vencimiento pasa al siguiente periodo
                    pago.ultimo_pago, pago.ultimo_comprobante, pago.proximo = d["fecha"], c, pago.siguiente()
                    pago.save(update_fields=["ultimo_pago", "ultimo_comprobante", "proximo"])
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
        p = S.cerrar_mes(e, anio, mes, request.user, cerrar, justificacion=request.data.get("justificacion", ""),
                         es_admin=rol_en(request, e) == "ADM")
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
    por_tercero = request.query_params.get("por_tercero") in ("1", "true", "si")
    try:
        filas, totales = S.balance_prueba(e, desde, hasta, nivel, tercero, por_tercero,
                                          request.query_params.get("cuenta_desde", ""), request.query_params.get("cuenta_hasta", ""))
    except S.ErrorContable as err:
        return _error(err)
    if request.query_params.get("formato") == "xlsx":
        return _xlsx(L.excel_balance(e, desde, hasta, nivel, filas, totales, por_tercero), f"balance-prueba-{e.nit}-{hasta}")
    return Response({"desde": desde, "hasta": hasta, "nivel": nivel, "filas": filas, "totales": totales,
                     "cuadra": totales["debitos"] == totales["creditos"], "por_tercero": por_tercero})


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


@api_view(["GET"])
@permission_classes(PERMISOS)
def libro_auxiliar(request):
    """?cuenta_desde=1&cuenta_hasta=96&desde&hasta&agrupar=normal|tercero|mes|mes_tercero|centro|retenciones
    &tercero=<id>&centro=<id>&formato=xlsx"""
    e = _empresa(request)
    qp = request.query_params
    d_cta, h_cta = qp.get("cuenta_desde", "").strip(), qp.get("cuenta_hasta", "").strip()
    if not (d_cta.isdigit() or h_cta.isdigit()) and qp.get("agrupar") != "retenciones":
        return _error("Indique las cuentas desde y hasta (ej. 11 a 11, o 1 a 96).")
    if (d_cta and not d_cta.isdigit()) or (h_cta and not h_cta.isdigit()):
        return _error("Las cuentas van solo con números.")
    hoy = date.today()
    desde = _fecha(qp.get("desde"), hoy.replace(month=1, day=1))
    hasta = _fecha(qp.get("hasta"), hoy)
    tercero = Tercero.objects.filter(pk=qp.get("tercero")).first() if qp.get("tercero") else None
    centro = Sede.objects.filter(empresa=e, pk=qp.get("centro")).first() if qp.get("centro") else None
    try:
        r = S.libro_auxiliar(e, d_cta, h_cta, desde, hasta, qp.get("agrupar") or "normal", tercero, centro)
    except S.ErrorContable as err:
        return _error(err)
    if qp.get("formato") == "xlsx":
        resp = HttpResponse(S.excel_libro_auxiliar(e, r, desde, hasta),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        resp["Content-Disposition"] = f'attachment; filename="libro-auxiliar-{hasta}.xlsx"'
        return resp
    return Response({**r, "desde": desde, "hasta": hasta, "agrupaciones": S.AGRUPACIONES})


# --------------------------------------------------------------------------- pagos programados
def _pago_json(p, hoy):
    dias = (p.proximo - hoy).days
    estado = "VEN" if dias < 0 else "HOY" if dias == 0 else "PRO" if dias <= 7 else "OK"
    return {"id": p.id, "categoria": p.categoria, "categoria_nombre": p.get_categoria_display(), "nombre": p.nombre,
            "tercero": p.tercero and {"id": p.tercero_id, "nit": p.tercero.nit, "nombre": p.tercero.nombre},
            "cuenta": p.cuenta and {"id": p.cuenta_id, "codigo": p.cuenta.codigo, "texto": str(p.cuenta)},
            "valor": p.valor, "frecuencia": p.frecuencia, "frecuencia_nombre": p.get_frecuencia_display(), "proximo": p.proximo,
            "dias": dias, "estado": estado, "referencia": p.referencia, "activo": p.activo, "ultimo_pago": p.ultimo_pago,
            "ultimo_comprobante": p.ultimo_comprobante and f"{p.ultimo_comprobante.clase}-{p.ultimo_comprobante.numero}"}


class PagoEntrada(serializers.ModelSerializer):
    class Meta:
        model = PagoProgramado
        fields = ["categoria", "nombre", "tercero", "cuenta", "valor", "frecuencia", "proximo", "referencia", "activo"]

    def validate_cuenta(self, c):
        if c and (c.empresa_id != self.context["empresa"].pk or not c.movimiento or len(c.codigo) < 6):
            raise serializers.ValidationError("Elija una subcuenta o auxiliar de esta empresa.")
        return c


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def pagos_programados(request):
    """Pagos recurrentes: lista con su estado (vencido, hoy, próximos 7 días) y alta de nuevos."""
    e = _empresa(request, APRUEBA if request.method == "POST" else LEE)
    if request.method == "POST":
        s = PagoEntrada(data=request.data, context={"empresa": e})
        s.is_valid(raise_exception=True)
        s.save(empresa=e)
    hoy = date.today()
    qs = PagoProgramado.objects.filter(empresa=e).select_related("tercero", "cuenta", "ultimo_comprobante")
    if request.query_params.get("todos") != "1":
        qs = qs.filter(activo=True)
    lista = [_pago_json(p, hoy) for p in qs]
    hasta = hoy + timedelta(days=30)
    return Response({"pagos": lista, "categorias": [{"id": v, "nombre": n} for v, n in PagoProgramado.Categoria.choices],
                     "frecuencias": [{"id": v, "nombre": n} for v, n in PagoProgramado.Frecuencia.choices],
                     "resumen": {"vencidos": sum(p["valor"] for p in lista if p["estado"] == "VEN"),
                                 "proximos_30": sum(p["valor"] for p in lista if p["activo"] and p["proximo"] <= hasta),
                                 "cantidad_vencidos": sum(1 for p in lista if p["estado"] == "VEN")}},
                    status=201 if request.method == "POST" else 200)


@api_view(["PATCH", "DELETE"])
@permission_classes(PERMISOS)
def pago_programado(request, pk):
    e = _empresa(request, APRUEBA)
    p = PagoProgramado.objects.filter(empresa=e, pk=pk).first()
    if p is None:
        return Response(status=404)
    if request.method == "DELETE":
        p.delete()
        return Response(status=204)
    if request.data.get("accion") == "omitir":  # pagado por fuera de Kaizen (débito automático ya contabilizado, etc.)
        p.proximo = p.siguiente()
        p.save(update_fields=["proximo"])
    else:
        s = PagoEntrada(p, data=request.data, partial=True, context={"empresa": e})
        s.is_valid(raise_exception=True)
        s.save()
    return Response(_pago_json(p, date.today()))


# --------------------------------------------------------------------------- archivos planos de pago a bancos
class FormatoPagoEntrada(serializers.ModelSerializer):
    class Meta:
        model = FormatoArchivoPago
        fields = ["nombre", "banco", "tipo", "separador", "extension", "fin_de_linea", "encabezado", "detalle", "pie",
                  "cuenta_origen", "tipo_cuenta_origen", "cuenta_contable", "codigos_tipo_cuenta", "activo"]

    def validate(self, d):
        from . import archivos_pago as AP

        for parte in ("encabezado", "detalle", "pie"):
            for c in d.get(parte) or []:
                if not isinstance(c, dict) or c.get("campo") not in AP.CAMPOS:
                    raise serializers.ValidationError({parte: f"Campo no válido: {c}"})
                if parte != "detalle" and AP.CAMPOS[c["campo"]][1] == "pago":
                    raise serializers.ValidationError({parte: f"«{c['campo']}» solo sirve en el detalle."})
        cc = d.get("cuenta_contable")
        if cc and cc.empresa_id != self.context["empresa"].pk:
            raise serializers.ValidationError({"cuenta_contable": "La cuenta no es de esta empresa."})
        return d


def _formato_json(f):
    return {"id": f.id, **FormatoPagoEntrada(f).data, "cuenta_contable": f.cuenta_contable and
            {"id": f.cuenta_contable_id, "codigo": f.cuenta_contable.codigo, "texto": str(f.cuenta_contable)}}


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def formatos_pago(request):
    """Formatos de archivo plano por banco. POST {plantilla: "generico_csv"} crea uno desde una plantilla."""
    from . import archivos_pago as AP

    e = _empresa(request, APRUEBA if request.method == "POST" else LEE)
    if request.method == "POST":
        datos = dict(AP.PLANTILLAS.get(request.data.get("plantilla"), {}), **{k: v for k, v in request.data.items() if k != "plantilla"})
        s = FormatoPagoEntrada(data=datos, context={"empresa": e})
        s.is_valid(raise_exception=True)
        f = s.save(empresa=e)
        return Response(_formato_json(f), status=201)
    return Response({"formatos": [_formato_json(f) for f in FormatoArchivoPago.objects.filter(empresa=e).select_related("cuenta_contable")],
                     "campos": [{"id": k, "nombre": n, "nivel": nv} for k, (n, nv) in AP.CAMPOS.items()],
                     "conversiones": [{"id": k, "nombre": n} for k, n in AP.FORMATOS.items()],
                     "plantillas": [{"id": k, "nombre": p["nombre"]} for k, p in AP.PLANTILLAS.items()],
                     "bancos": [{"nombre": n, "codigo": c} for n, c in AP.BANCOS],
                     "tipos_cuenta": [{"id": v, "nombre": n} for v, n in CuentaBancariaTercero.Tipo.choices]})


@api_view(["PATCH", "DELETE"])
@permission_classes(PERMISOS)
def formato_pago(request, pk):
    e = _empresa(request, APRUEBA)
    f = FormatoArchivoPago.objects.filter(empresa=e, pk=pk).first()
    if f is None:
        return Response(status=404)
    if request.method == "DELETE":
        f.delete()
        return Response(status=204)
    s = FormatoPagoEntrada(f, data=request.data, partial=True, context={"empresa": e})
    s.is_valid(raise_exception=True)
    return Response(_formato_json(s.save()))


class CuentaTerceroEntrada(serializers.ModelSerializer):
    class Meta:
        model = CuentaBancariaTercero
        fields = ["tercero", "banco", "codigo_banco", "tipo", "numero", "correo", "principal"]

    def validate_numero(self, v):
        v = "".join(ch for ch in v if ch.isalnum())
        if len(v) < 4:
            raise serializers.ValidationError("Número de cuenta no válido.")
        return v


def _cuenta_tercero_json(c):
    return {"id": c.id, "tercero": c.tercero_id, "banco": c.banco, "codigo_banco": c.codigo_banco, "tipo": c.tipo,
            "tipo_nombre": c.get_tipo_display(), "numero": c.numero, "correo": c.correo, "principal": c.principal}


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def cuentas_terceros(request):
    """Cuentas bancarias de los terceros de esta empresa. ?terceros=1,2,3"""
    e = _empresa(request, APRUEBA if request.method == "POST" else LEE)
    if request.method == "POST":
        s = CuentaTerceroEntrada(data=request.data)
        s.is_valid(raise_exception=True)
        with transaction.atomic():
            if s.validated_data.get("principal", True):
                CuentaBancariaTercero.objects.filter(empresa=e, tercero=s.validated_data["tercero"]).update(principal=False)
            c, _ = CuentaBancariaTercero.objects.update_or_create(
                empresa=e, tercero=s.validated_data["tercero"], numero=s.validated_data["numero"],
                defaults={k: v for k, v in s.validated_data.items() if k not in ("tercero", "numero")})
        return Response(_cuenta_tercero_json(c), status=201)
    ids = [int(x) for x in request.query_params.get("terceros", "").split(",") if x.strip().isdigit()]
    qs = CuentaBancariaTercero.objects.filter(empresa=e)
    if ids:
        qs = qs.filter(tercero_id__in=ids)
    return Response([_cuenta_tercero_json(c) for c in qs])


@api_view(["POST"])
@permission_classes(PERMISOS)
def archivo_pago(request):
    """Genera el archivo plano: {formato, fecha_pago, pagos: [{tercero, valor, referencia}]}. Agrupa por tercero."""
    from . import archivos_pago as AP

    e = _empresa(request, APRUEBA)
    f = FormatoArchivoPago.objects.filter(empresa=e, pk=request.data.get("formato"), activo=True).first()
    if f is None:
        return _error("Elija el formato del banco.")
    fecha_pago = _fecha(request.data.get("fecha_pago"), date.today())
    agrupado = {}
    for p in request.data.get("pagos") or []:
        try:
            valor = Decimal(str(p.get("valor") or "0"))
        except Exception:
            return _error("Hay un valor no válido.")
        g = agrupado.setdefault(int(p.get("tercero") or 0), {"valor": Decimal("0"), "refs": []})
        g["valor"] += valor
        if p.get("referencia"):
            g["refs"].append(str(p["referencia"]))
    terceros = {t.id: t for t in Tercero.objects.filter(pk__in=agrupado)}
    cuentas = {c.tercero_id: c for c in CuentaBancariaTercero.objects.filter(empresa=e, tercero_id__in=agrupado, principal=True)}
    faltan = [terceros[i].nombre if i in terceros else "Sin tercero" for i in agrupado if i not in cuentas]
    if faltan:
        return _error("Falta la cuenta bancaria de: " + ", ".join(faltan) + ".")
    pagos = [{"tercero": terceros[i], "cuenta": cuentas[i], "valor": g["valor"], "referencia": " ".join(g["refs"])[:60]}
             for i, g in agrupado.items()]
    try:
        contenido, nombre = AP.generar(f, e, pagos, fecha_pago, secuencia=int(request.data.get("secuencia") or 1))
    except AP.ErrorArchivo as err:
        return _error(err)
    resp = HttpResponse(contenido, content_type="text/plain; charset=latin-1")
    resp["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return resp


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


@api_view(["POST"])
@permission_classes(PERMISOS)
def migrar_wo_auxiliar(request):
    """Migración desde World Office con el libro auxiliar (PDF): saldo inicial y cada comprobante original de WO.
    Opcionales: listado de terceros (Excel) y balance de prueba por tercero al día anterior al libro (PDF)."""
    from .migracion_wo_auxiliar import migrar_auxiliar

    e = _empresa(request, APRUEBA)
    auxiliar, terceros, balance = (request.FILES.get(k) for k in ("auxiliar", "terceros", "balance"))
    if auxiliar is None or not auxiliar.name.lower().endswith(".pdf"):
        return _error("Adjunte el libro auxiliar de World Office en PDF.")
    if terceros is not None and not terceros.name.lower().endswith((".xlsx", ".xlsm")):
        return _error("El listado de terceros debe ser el Excel que exporta World Office (.xlsx).")
    if balance is not None and not balance.name.lower().endswith(".pdf"):
        return _error("El balance por tercero debe ser el PDF de World Office.")
    if auxiliar.size > 60 * 1024 * 1024:
        return _error("El PDF supera 60 MB: expórtelo por partes (por ejemplo, un semestre).")
    try:
        r = migrar_auxiliar(e, terceros, auxiliar.read(), balance.read() if balance else None,
                            registrar=str(request.data.get("registrar", "")) in ("1", "true", "si"), usuario=request.user)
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


# --------------------------------------------------------------------------- activos fijos
CAMPOS_ACTIVO = ["codigo", "nombre", "grupo", "area", "cuenta_activo", "cuenta_depreciacion", "cuenta_gasto",
                 "centro_costo", "proveedor", "factura", "serie", "ubicacion", "fecha_compra", "inicio_depreciacion",
                 "costo", "valor_residual", "vida_util_meses", "depreciacion_inicial", "meses_depreciados_inicial"]
FINANCIEROS = {"grupo", "cuenta_activo", "cuenta_depreciacion", "cuenta_gasto", "fecha_compra", "inicio_depreciacion",
               "costo", "valor_residual", "vida_util_meses", "depreciacion_inicial", "meses_depreciados_inicial"}


class ActivoSerializer(serializers.ModelSerializer):
    inicio_depreciacion = serializers.DateField(required=False, allow_null=True)

    class Meta:
        model = ActivoFijo
        fields = CAMPOS_ACTIVO
        extra_kwargs = {"cuenta_activo": {"required": False, "allow_null": True}, "codigo": {"validators": []}}


def _activo_json(a, detalle=False):
    e = AF.estado_de(a)
    d = {"id": a.id, "codigo": a.codigo, "nombre": a.nombre, "grupo": a.grupo, "grupo_nombre": a.get_grupo_display(),
         "area": a.area, "estado": a.estado, "estado_nombre": a.get_estado_display(), "fecha_compra": a.fecha_compra,
         "inicio_depreciacion": a.inicio_depreciacion, "costo": a.costo, "valor_residual": a.valor_residual,
         "vida_util_meses": a.vida_util_meses, "depreciado": e["depreciado"], "valor_en_libros": e["valor_en_libros"],
         "meses_restantes": e["meses_restantes"], "cuota": AF.cuota(a), "ubicacion": a.ubicacion, "serie": a.serie,
         "factura": a.factura, "fecha_baja": a.fecha_baja,
         "cuenta_activo": a.cuenta_activo_id, "cuenta_depreciacion": a.cuenta_depreciacion_id,
         "cuenta_gasto": a.cuenta_gasto_id, "centro_costo": a.centro_costo_id, "proveedor": a.proveedor_id,
         "depreciacion_inicial": a.depreciacion_inicial, "meses_depreciados_inicial": a.meses_depreciados_inicial,
         "cuentas": {k: (f"{c.codigo} {c.nombre}" if c else "") for k, c in
                     (("activo", a.cuenta_activo), ("depreciacion", a.cuenta_depreciacion), ("gasto", a.cuenta_gasto))}}
    if detalle:
        d["depreciaciones"] = [{"anio": x.anio, "mes": x.mes, "valor": x.valor,
                                "comprobante": f"{x.comprobante.clase}-{x.comprobante.numero}"}
                               for x in a.depreciaciones.select_related("comprobante").order_by("-anio", "-mes")]
        d["editable_todo"] = not a.depreciaciones.exists() and a.estado == ActivoFijo.Estado.ACTIVO
    return d


def _guardar_activo(e, datos, activo=None):
    s = ActivoSerializer(activo, data=datos, partial=activo is not None)
    s.is_valid(raise_exception=True)
    v = s.validated_data
    if activo is not None and (activo.depreciaciones.exists() or activo.estado != ActivoFijo.Estado.ACTIVO):
        cambia = [k for k in v if k in FINANCIEROS and v[k] != getattr(activo, k)]
        if cambia:
            raise serializers.ValidationError({"error": "El activo ya tiene depreciación registrada en Kaizen: solo se "
                                               "cambian los datos descriptivos (nombre, ubicación, serie, área de gasto…)."})
    a = activo or ActivoFijo(empresa=e)
    for k, val in v.items():
        setattr(a, k, val)
    a.empresa = e
    if ActivoFijo.objects.filter(empresa=e, codigo=a.codigo).exclude(pk=a.pk).exists():
        raise serializers.ValidationError({"codigo": "Ya existe un activo con ese código."})
    for campo, modelo in (("centro_costo", Sede), ("proveedor", None)):
        obj = getattr(a, campo)
        if obj is not None and modelo is Sede and obj.empresa_id != e.id:
            raise serializers.ValidationError({campo: "No es de esta empresa."})
    AF.completar(a)
    if a.cuenta_activo_id is None:
        raise serializers.ValidationError({"cuenta_activo": "Elija la cuenta del activo (no encontré una cuenta de "
                                                            "movimiento activa para el grupo)."})
    errores = AF.validar(a)
    if errores:
        raise serializers.ValidationError(errores)
    a.save()
    return a


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def activos(request):
    if request.method == "GET":
        e = _empresa(request)
        qs = ActivoFijo.objects.filter(empresa=e).select_related("cuenta_activo", "cuenta_depreciacion", "cuenta_gasto")
        if request.query_params.get("estado"):
            qs = qs.filter(estado=request.query_params["estado"])
        lista = [_activo_json(a) for a in qs]
        return Response({"activos": lista, "resumen": AF.resumen(e),
                         "grupos": [{"id": g.value, "nombre": g.label} for g in GrupoActivo],
                         "areas": [{"id": x.value, "nombre": x.label} for x in ActivoFijo.Area]})
    e = _empresa(request, APRUEBA)
    a = _guardar_activo(e, request.data)
    return Response(_activo_json(a, detalle=True), status=201)


@api_view(["GET", "PATCH"])
@permission_classes(PERMISOS)
def activo(request, pk):
    e = _empresa(request, LEE if request.method == "GET" else APRUEBA)
    a = ActivoFijo.objects.filter(empresa=e, pk=pk).first()
    if a is None:
        raise NotFound("Activo no encontrado.")
    if request.method == "PATCH":
        a = _guardar_activo(e, request.data, a)
    return Response(_activo_json(a, detalle=True))


@api_view(["GET"])
@permission_classes(PERMISOS)
def activos_sugerencia(request):
    e = _empresa(request)
    grupo = request.query_params.get("grupo", "")
    if grupo not in GrupoActivo.values:
        return _error("Grupo no válido.")
    s = AF.cuentas_sugeridas(e, grupo, request.query_params.get("area", ActivoFijo.Area.ADMINISTRACION))
    return Response({k: (v.id if hasattr(v, "id") else v) for k, v in s.items()} |
                    {"nombres": {k: f"{v.codigo} {v.nombre}" for k, v in s.items() if hasattr(v, "codigo")}})


@api_view(["POST"])
@permission_classes(PERMISOS)
def activos_depreciar(request):
    """Vista previa o registro de la depreciación de un mes."""
    e = _empresa(request, APRUEBA)
    try:
        anio, mes = int(request.data.get("anio")), int(request.data.get("mes"))
        if not 1 <= mes <= 12:
            raise ValueError
    except (TypeError, ValueError):
        return _error("Indique el año y el mes.")
    try:
        r = AF.depreciar_mes(e, anio, mes, usuario=request.user,
                             registrar=str(request.data.get("registrar", "")).lower() in ("1", "true", "si"))
    except S.ErrorContable as err:
        return _error(err)
    return Response(r, status=201 if r["registrado"] else 200)


@api_view(["POST"])
@permission_classes(PERMISOS)
def activo_baja(request, pk):
    e = _empresa(request, APRUEBA)
    a = ActivoFijo.objects.filter(empresa=e, pk=pk).first()
    if a is None:
        raise NotFound("Activo no encontrado.")
    motivo = request.data.get("motivo")
    if motivo not in (ActivoFijo.Estado.VENDIDO, ActivoFijo.Estado.RETIRADO):
        return _error("Indique si el activo se vendió o se da de baja.")
    contrapartida = tercero = None
    if request.data.get("contrapartida"):
        contrapartida = CuentaPUC.objects.filter(empresa=e, pk=request.data["contrapartida"]).first()
    if request.data.get("tercero"):
        tercero = Tercero.objects.filter(pk=request.data["tercero"]).first()
    try:
        precio = Decimal(str(request.data.get("precio") or 0))
        c = AF.dar_de_baja(a, _fecha(request.data.get("fecha"), date.today()), motivo, precio, contrapartida, tercero,
                           request.user, str(request.data.get("nota", ""))[:200])
    except S.ErrorContable as err:
        return _error(err)
    except ArithmeticError:
        return _error("Precio no válido.")
    a.refresh_from_db()
    return Response({**_activo_json(a, detalle=True), "comprobante": f"{c.clase}-{c.numero}"}, status=201)


@api_view(["GET"])
@permission_classes(PERMISOS)
def activos_cuadre(request):
    e = _empresa(request)
    return Response(AF.cuadre(e, _fecha(request.query_params.get("corte"), date.today())))


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def activos_importar(request):
    if request.method == "GET":
        _empresa(request)
        r = HttpResponse(AF.plantilla(),
                         content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = 'attachment; filename="plantilla-activos-kaizen.xlsx"'
        return r
    e = _empresa(request, APRUEBA)
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith((".xlsx", ".xlsm")):
        return _error("Adjunte el Excel de activos (.xlsx).")
    r = AF.importar(archivo, e, registrar=str(request.data.get("registrar", "")).lower() in ("1", "true", "si"))
    return Response(r.dict())


# --------------------------------------------------------------------------- tarjetas y plataformas
@api_view(["GET"])
@permission_classes(PERMISOS)
def recaudos(request):
    e = _empresa(request)
    return Response({"formas": R.formas_de_cobro(e), "estandar": [f for f, _ in R.ESTANDAR]})


@api_view(["POST"])
@permission_classes(PERMISOS)
def recaudos_preparar(request):
    e = _empresa(request, APRUEBA)
    r = R.preparar(e, request.data.get("formas") or None)
    return Response({**r, "formas": R.formas_de_cobro(e)})


@api_view(["POST"])
@permission_classes(PERMISOS)
def recaudos_abono(request):
    from empresas.models import FormaPago

    e = _empresa(request, APRUEBA)
    d = request.data
    forma = FormaPago.objects.filter(empresa=e, pk=d.get("forma")).select_related("cuenta").first()
    banco = CuentaPUC.objects.filter(empresa=e, pk=d.get("banco"), movimiento=True, activa=True).first()
    if forma is None or banco is None:
        return _error("Elija la forma de cobro y la cuenta del banco donde llegó el abono.")
    try:
        v = {k: Decimal(str(d.get(k) or 0)) for k in ("bruto", "comision", "iva_comision", "retefuente", "reteiva", "reteica")}
    except ArithmeticError:
        return _error("Valores no válidos.")
    tercero = Tercero.objects.filter(pk=d.get("tercero")).first() if d.get("tercero") else None
    a = R.Abono(forma=forma, fecha=_fecha(d.get("fecha"), date.today()), banco=banco, referencia=str(d.get("referencia", ""))[:80],
                tercero=tercero, **v)
    try:
        c = R.registrar_abono(e, a, request.user)
    except S.ErrorContable as err:
        return _error(err)
    return Response({"comprobante": f"{c.clase}-{c.numero}", "neto": a.neto, "formas": R.formas_de_cobro(e)}, status=201)

# --------------------------------------------------------------------------- estados financieros y libros
def _xlsx(contenido, nombre):
    r = HttpResponse(contenido, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    r["Content-Disposition"] = f'attachment; filename="{nombre}.xlsx"'
    return r


def _nivel(request, defecto=4):
    try:
        n = int(request.query_params.get("nivel", defecto))
    except ValueError:
        return defecto
    return n if n in (0, 1, 2, 4, 6, 8) else defecto


@api_view(["GET"])
@permission_classes(PERMISOS)
def estados_financieros(request):
    """Situación financiera al corte y resultados del periodo, comparados con el mismo periodo del año anterior."""
    e = _empresa(request)
    hoy = date.today()
    corte = _fecha(request.query_params.get("corte"), hoy)
    desde = _fecha(request.query_params.get("desde"), corte.replace(month=1, day=1))
    if desde > corte:
        return _error("La fecha inicial es posterior al corte.")
    nivel = _nivel(request, 4)
    nivel = nivel if nivel in (2, 4, 6, 8) else 4  # 8: auxiliar (cuenta de movimiento)
    if request.query_params.get("vista") == "mensual":
        datos = EF.estados_mensuales(e, desde, corte, nivel)
        if request.query_params.get("formato") == "xlsx":
            return _xlsx(EF.excel_mensual(datos), f"estados-financieros-mes-a-mes-{e.nit}-{corte}")
        return Response(datos)
    datos = EF.estados(e, corte, desde, nivel, comparar=request.query_params.get("comparar", "1") != "0")
    if request.query_params.get("formato") == "xlsx":
        return _xlsx(EF.excel(datos), f"estados-financieros-{e.nit}-{corte}")
    return Response(datos)


@api_view(["GET"])
@permission_classes(PERMISOS)
def libro(request, tipo):
    e = _empresa(request)
    hoy = date.today()
    q = request.query_params
    if tipo == "auxiliar":
        codigo = q.get("cuenta", "").strip()
        if codigo and not codigo.isdigit():
            return _error("El código de la cuenta solo lleva números.")
        tercero = Tercero.objects.filter(pk=q.get("tercero")).first() if q.get("tercero") else None
        try:
            datos = L.auxiliar_agrupado(e, codigo, _fecha(q.get("desde"), hoy.replace(month=1, day=1)), _fecha(q.get("hasta"), hoy),
                                        q.get("agrupar", "mes_tercero"), tercero, q.get("cuenta_desde", ""), q.get("cuenta_hasta", ""))
        except (ValueError, S.ErrorContable) as err:
            return _error(err)
    elif tipo == "mayor":
        try:
            anio = int(q.get("anio", hoy.year))
        except ValueError:
            return _error("Año no válido.")
        try:
            datos = L.mayor_y_balances(e, anio, _nivel(request, 4) or 4, q.get("cuenta_desde", ""), q.get("cuenta_hasta", ""))
        except S.ErrorContable as err:
            return _error(err)
    elif tipo == "diario":
        try:
            datos = L.diario(e, _fecha(q.get("desde"), hoy.replace(day=1)), _fecha(q.get("hasta"), hoy), _nivel(request, 6) or 6,
                             q.get("cuenta_desde", ""), q.get("cuenta_hasta", ""))
        except S.ErrorContable as err:
            return _error(err)
    else:
        raise NotFound("Libro no encontrado.")
    if q.get("formato") == "xlsx":
        return _xlsx(L.excel(tipo, datos, e), f"libro-{tipo}-{e.nit}")
    return Response(datos)


# --------------------------------------------------------------------------- ventas de otros POS (Gama, SoftRestaurant, Intuipos)
@api_view(["GET", "PATCH"])
@permission_classes(PERMISOS)
def ventas_externas_config(request, sistema):
    from . import ventas_externas as VX
    from .models import VentasExternas

    if sistema not in VentasExternas.Sistema.values:
        raise NotFound("Sistema no reconocido.")
    e = _empresa(request, LEE if request.method == "GET" else APRUEBA)
    conf = VX.configuracion(e, sistema)
    if request.method == "PATCH":
        try:
            VX.guardar_config(e, conf, request.data)
        except S.ErrorContable as err:
            return _error(err)
    return Response(VX.config_json(conf))


@api_view(["POST"])
@permission_classes(PERMISOS)
@parser_classes([MultiPartParser])
def ventas_externas_importar(request):
    """Reporte diario de otro POS. Sin «registrar» es la vista previa; con «registrar» crea un comprobante POS por día."""
    from . import ventas_externas as VX

    e = _empresa(request, APRUEBA)
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith((".xlsx", ".xls", ".xlsm")):
        return _error("Adjunte el reporte del POS en Excel.")
    try:
        r = VX.importar(e, archivo, registrar=str(request.data.get("registrar", "")).lower() in ("1", "true", "si"),
                        usuario=request.user)
    except VX.FormatoNoSoportado as err:
        return _error(err)
    except Exception:  # noqa: BLE001 — archivo dañado o que no es Excel
        return _error("No pude abrir el archivo como Excel. Ábralo en Excel y guárdelo como .xlsx.")
    return Response(r)


# --------------------------------------------------------------------------- conciliación bancaria
def _extracto(request, pk, roles=LEE):
    from .models import ExtractoBancario

    e = _empresa(request, roles)
    x = ExtractoBancario.objects.filter(empresa=e, pk=pk).select_related("cuenta").first()
    if x is None:
        raise NotFound("Extracto no encontrado.")
    return x


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
@parser_classes([MultiPartParser])
def conciliaciones(request):
    from . import conciliacion as CB
    from .models import ExtractoBancario

    if request.method == "GET":
        e = _empresa(request)
        bancos = CuentaPUC.objects.filter(empresa=e, movimiento=True, activa=True).filter(
            Q(codigo__startswith="1110") | Q(codigo__startswith="1120")).order_by("codigo")
        return Response({
            "bancos": [{"id": c.id, "codigo": c.codigo, "nombre": c.nombre} for c in bancos],
            "extractos": [{"id": x.id, "cuenta": f"{x.cuenta.codigo} {x.cuenta.nombre}", "desde": x.desde, "hasta": x.hasta,
                           "saldo_banco": x.saldo_final, "estado": x.estado, "estado_nombre": x.get_estado_display(),
                           "lineas": x.lineas.count(), "pendientes": x.lineas.filter(movimiento__isnull=True).count()}
                          for x in ExtractoBancario.objects.filter(empresa=e).select_related("cuenta")[:60]]})
    e = _empresa(request, APRUEBA)
    d = request.data
    cuenta = CuentaPUC.objects.filter(empresa=e, pk=d.get("cuenta")).first()
    archivo = request.FILES.get("archivo")
    if cuenta is None or archivo is None:
        return _error("Elija la cuenta de bancos y adjunte el extracto (Excel o CSV).")
    desde, hasta = _fecha(d.get("desde"), None), _fecha(d.get("hasta"), None)
    if not desde or not hasta or desde > hasta:
        return _error("Indique el periodo del extracto (desde y hasta).")
    try:
        saldo = Decimal(str(d["saldo_final"]).replace(",", "")) if str(d.get("saldo_final", "")).strip() else None
    except ArithmeticError:
        return _error("Saldo final no válido.")
    try:
        x, r = CB.importar(e, cuenta, archivo, archivo.name, desde, hasta, saldo, request.user)
    except S.ErrorContable as err:
        return _error(err)
    return Response({**r, **CB.informe(x)}, status=201)


@api_view(["GET", "DELETE"])
@permission_classes(PERMISOS)
def conciliacion(request, pk):
    from . import conciliacion as CB
    from .models import ExtractoBancario

    if request.method == "DELETE":
        x = _extracto(request, pk, APRUEBA)
        if x.estado == ExtractoBancario.Estado.CERRADO:
            return _error("El extracto ya está conciliado y cerrado.")
        x.delete()  # las notas bancarias registradas quedan en libros
        return Response(status=204)
    return Response(CB.informe(_extracto(request, pk)))


@api_view(["POST"])
@permission_classes(PERMISOS)
def conciliacion_accion(request, pk, accion):
    from . import conciliacion as CB

    x = _extracto(request, pk, APRUEBA)
    try:
        if accion == "cruzar":
            CB.cruzar_manual(x, request.data.get("linea"), request.data.get("movimiento"))
        elif accion == "automatico":
            CB.cruzar(x)
        elif accion == "notas":
            c = CB.registrar_notas(x, request.data.get("partidas") or [], request.user)
            return Response({"comprobante": f"{c.clase}-{c.numero}", **CB.informe(x)}, status=201)
        elif accion == "cerrar":
            return Response(CB.cerrar(x))
        else:
            raise NotFound()
    except S.ErrorContable as err:
        return _error(err)
    return Response(CB.informe(x))


# --------------------------------------------------------------------------- certificados de retención
@api_view(["GET"])
@permission_classes(PERMISOS)
def certificados(request):
    """?tipo=fuente|iva|ica&desde=&hasta= → lista por tercero; con &tercero=<id> → el certificado de ese tercero."""
    from . import certificados as CR

    e = _empresa(request)
    tipo = request.query_params.get("tipo", "fuente")
    if tipo not in CR.TIPOS:
        return _error("Tipo de certificado no válido (fuente, iva o ica).")
    hoy = date.today()
    desde = _fecha(request.query_params.get("desde"), date(hoy.year - 1, 1, 1))
    hasta = _fecha(request.query_params.get("hasta"), date(hoy.year - 1, 12, 31))
    tercero = Tercero.objects.filter(pk=request.query_params.get("tercero")).first() if request.query_params.get("tercero") else None
    datos = CR.calcular(e, tipo, desde, hasta, tercero)
    filas = [{"tercero_id": tid, "nit": d["tercero"].nit, "dv": d["tercero"].dv, "nombre": d["tercero"].nombre,
              "base": d["base"], "retenido": d["retenido"], "conceptos": d["conceptos"]}
             for tid, d in sorted(datos.items(), key=lambda x: x[1]["tercero"].nombre)]
    return Response({"tipo": tipo, "nombre": CR.TIPOS[tipo]["nombre"], "desde": desde, "hasta": hasta,
                     "retenedor": CR.retenedor(e), "expedido": hoy, "terceros": filas,
                     "total": sum((f["retenido"] for f in filas), Decimal(0))})


# --------------------------------------------------------------------------- liquidación de impuestos y conciliación
def _tarifa(request, clave="tarifa"):
    v = request.query_params.get(clave)
    if v in (None, ""):
        return None
    try:
        return Decimal(v.replace(",", "."))
    except ArithmeticError:
        raise serializers.ValidationError({"error": "Tarifa no válida."})


@api_view(["GET"])
@permission_classes(PERMISOS)
def liquidacion_impuesto(request):
    """?impuesto=fuente|iva|inc|reteica|ica|simple&desde&hasta[&tarifa] → renglones y valor a pagar según libros."""
    from . import impuestos as IM

    e = _empresa(request)
    imp = request.query_params.get("impuesto", "fuente")
    if imp not in IM.IMPUESTOS:
        return _error("Impuesto no reconocido.")
    hoy = date.today()
    ini = hoy.replace(day=1) - timedelta(days=1)
    desde = _fecha(request.query_params.get("desde"), ini.replace(day=1))
    hasta = _fecha(request.query_params.get("hasta"), ini)
    liq = IM.liquidar(e, imp, desde, hasta, _tarifa(request))
    if request.query_params.get("formato") == "pdf":
        from django.http import HttpResponse

        from .borradores import generar

        quien = request.user.get_full_name() or request.user.get_username()
        r = HttpResponse(generar(e, liq, quien), content_type="application/pdf")
        r["Content-Disposition"] = f'attachment; filename="borrador-{liq["formulario"]}-{e.nit}-{desde:%Y%m}.pdf"'
        return r
    return Response(liq)


@api_view(["POST"])
@permission_classes(PERMISOS)
def grupos_simple(request):
    """{"4140": 3, …}: grupo del SIMPLE de cada cuenta de ingresos (para separar el formulario 2593)."""
    from . import impuestos as IM

    e = _empresa(request, APRUEBA)
    nuevos = {}
    for cuenta, grupo in (request.data or {}).items():
        if not (str(cuenta).isdigit() and len(str(cuenta)) == 4 and str(cuenta).startswith("41")) or int(grupo) not in IM.GRUPOS_SIMPLE:
            return _error("Use cuentas 41 de 4 dígitos y grupos 1 a 4.")
        nuevos[str(cuenta)] = int(grupo)
    e.grupos_simple = {**(e.grupos_simple or {}), **nuevos}
    e.save(update_fields=["grupos_simple"])
    return Response(e.grupos_simple)


@api_view(["GET"])
@permission_classes(PERMISOS)
def conciliacion_declaraciones(request):
    """Control y auditoría: por impuesto y periodo, libros vs. declarado en la tarea, diferencia y acumulado del año."""
    from . import impuestos as IM

    e = _empresa(request)
    try:
        anio = int(request.query_params.get("anio") or date.today().year)
    except ValueError:
        return _error("Año no válido.")
    return Response(IM.conciliacion(e, anio, {"ica": _tarifa(request, "tarifa_ica"), "simple": _tarifa(request, "tarifa_simple")}))


# --------------------------------------------------------------------------- exógena
@api_view(["GET"])
@permission_classes(PERMISOS)
def exogena(request):
    """?anio=2026 → resumen por formato; &formato=xlsx (y opcional &solo=1001) → Excel para el prevalidador."""
    from . import exogena as EX

    e = _empresa(request)
    try:
        anio = int(request.query_params.get("anio") or date.today().year - 1)
    except ValueError:
        return _error("Año no válido.")
    if request.query_params.get("formato") == "xlsx":
        solo = request.query_params.get("solo") or None
        if solo and solo not in EX.FORMATOS:
            return _error("Formato no reconocido.")
        return _xlsx(EX.excel(e, anio, solo), f"exogena-{e.nit}-{anio}{'-' + solo if solo else ''}")
    return Response(EX.resumen(e, anio))


@api_view(["GET", "PUT"])
@permission_classes(PERMISOS)
def exogena_configuracion(request):
    """Mapeo cuenta → formato y concepto, y topes de cuantías menores. PUT con «validar»: el contador la aprueba."""
    from django.utils import timezone

    from . import exogena as EX

    e = _empresa(request, LEE if request.method == "GET" else APRUEBA)
    c = EX.configuracion(e)
    if request.method == "PUT":
        d = request.data
        if "mapeo" in d:
            mapeo = []
            for m in d["mapeo"] or []:
                f, p, k = str(m.get("formato", "")), str(m.get("prefijo", "")).strip(), str(m.get("concepto", "")).strip()
                if f not in EX.FORMATOS or not p.isdigit() or (EX.FORMATOS[f]["con_concepto"] and not k.isdigit()):
                    return _error(f"Regla no válida: formato {f}, cuenta {p}, concepto {k}.")
                mapeo.append({"formato": f, "prefijo": p, "concepto": k})
            c.mapeo = mapeo
        if "topes" in d:
            try:
                c.topes = {f: int(Decimal(str(v))) for f, v in (d["topes"] or {}).items() if f in EX.FORMATOS}
            except ArithmeticError:
                return _error("Topes no válidos.")
        if d.get("restablecer"):
            c.mapeo = []
            c.save()
            c = EX.configuracion(e)
        c.validada_por, c.validada_en = (request.user, timezone.now()) if d.get("validar") else (None, None)
        c.save()
    return Response({"mapeo": c.mapeo, "topes": c.topes, "validada_en": c.validada_en,
                     "validada_por": c.validada_por.get_username() if c.validada_por_id else "",
                     "formatos": [{"formato": f, "nombre": v["nombre"], "con_concepto": v["con_concepto"]} for f, v in EX.FORMATOS.items()]})


@api_view(["GET"])
def consolidado(request):
    """?empresas=1,2,3&desde&hasta&nivel=4&eliminar=1 — EEFF consolidados de empresas que el usuario puede ver."""
    from datetime import date

    from empresas.models import empresas_de

    from .consolidado import consolidar

    ids = [int(x) for x in request.query_params.get("empresas", "").split(",") if x.strip().isdigit()]
    if len(ids) < 2:
        return _error("Elija al menos dos empresas para consolidar.")
    visibles = empresas_de(request.user).filter(pk__in=ids, programa_contable="KAI")
    if visibles.count() != len(set(ids)):
        return _error("Alguna empresa no está a su alcance o no lleva la contabilidad en Kaizen.")
    hoy = date.today()
    desde = _fecha(request.query_params.get("desde"), hoy.replace(month=1, day=1))
    hasta = _fecha(request.query_params.get("hasta"), hoy)
    nivel = int(request.query_params.get("nivel") or 4)
    if nivel not in (1, 2, 4, 6):
        return _error("Nivel no válido (1, 2, 4 o 6).")
    return Response(consolidar(visibles.order_by("razon_social"), desde, hasta, nivel, request.query_params.get("eliminar") == "1"))


@api_view(["GET"])
@permission_classes(PERMISOS)
def auditoria(request):
    """?anio&mes — auditoría estricta del mes: hallazgos críticos (bloquean el cierre) y advertencias, con su norma y evidencia."""
    from .auditoria import auditar

    e = _empresa(request)
    hoy = date.today()
    try:
        anio = int(request.query_params.get("anio") or hoy.year)
        mes = int(request.query_params.get("mes") or hoy.month)
        assert 1 <= mes <= 12
    except (ValueError, AssertionError):
        return _error("Indique el año y el mes.")
    return Response(auditar(e, anio, mes))


# --------------------------------------------------------------------------- factura de compra manual
@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def compras(request):
    """GET ?q=: productos activos para las líneas de inventario y conceptos de retención.
    POST {tercero, numero, fecha, vence, forma: credito|contado, cuenta_pago, iva_incluido, centro_costo, concepto,
    retenciones, lineas: [{producto, cantidad, costo} | {cuenta, descripcion, cantidad, valor}] con {iva, descuento},
    registrar}: sin «registrar» devuelve la vista previa del asiento."""
    from . import compras as CO

    e = _empresa(request)
    if request.method == "GET":
        from inventario.models import ProductoEmpresa
        from tributario.models import ConceptoRetencion

        q = request.query_params.get("q", "").strip()
        productos = ProductoEmpresa.objects.filter(empresa=e, activo=True).select_related("producto", "producto__unidad")
        if q:
            productos = productos.filter(Q(producto__nombre__icontains=q) | Q(codigo_programa__icontains=q))
        conceptos = {}
        for c in ConceptoRetencion.objects.order_by("-tabla__vigente_desde").values("codigo", "nombre"):
            conceptos.setdefault(c["codigo"], c["nombre"])
        return Response({"productos": [{"id": p.id, "nombre": p.producto.nombre, "unidad": p.producto.unidad.nombre,
                                        "costo": p.costo_promedio} for p in productos[:30]],
                         "conceptos": [{"codigo": k, "nombre": v} for k, v in sorted(conceptos.items(), key=lambda x: x[1])]})
    try:
        if request.data.get("registrar"):
            comp = CO.registrar(e, request.data, request.user)
            return Response({"id": comp.id, "numero": f"{comp.clase}-{comp.numero}"}, status=201)
        return Response(CO.vista(CO.armar(e, request.data)))
    except S.ErrorContable as err:
        return _error(err)
    except ValueError as err:
        return _error(err)


@api_view(["GET"])
@permission_classes(PERMISOS)
def informe_gerencial(request):
    """?corte=AAAA-MM-DD&meta=12&cuentas=61350502,… — informe gerencial en Excel (seis hojas) desde los libros."""
    from . import informe_gerencial as IG

    e = _empresa(request)
    corte = _fecha(request.query_params.get("corte"), date.today())
    try:
        meta = Decimal(str(request.query_params.get("meta") or "12"))
    except Exception:  # noqa: BLE001
        return _error("La meta de crecimiento va en porcentaje, por ejemplo 12.")
    cuentas = [c.strip() for c in (request.query_params.get("cuentas") or "").split(",") if c.strip().isdigit()]
    return _xlsx(IG.excel(e, corte, meta, cuentas or None), f"informe-gerencial-{e.nit}-{corte}")


@api_view(["GET"])
@permission_classes([ConEmpresaActiva])
def reportes_ventas(request):
    """?reporte=cliente|producto|vendedor|…&desde&hasta&formato=xlsx — reportes de ventas del POS, la FE y los libros."""
    from . import reportes_ventas as RV

    e = _empresa(request)
    hoy = date.today()
    if not request.query_params.get("reporte"):
        return Response({"reportes": [{"id": k, "nombre": v} for k, v in RV.REPORTES.items()]})
    desde = _fecha(request.query_params.get("desde"), hoy.replace(day=1))
    hasta = _fecha(request.query_params.get("hasta"), hoy)
    try:
        datos = RV.generar(e, request.query_params["reporte"], desde, hasta)
    except RV.ErrorReporte as err:
        return _error(err)
    if request.query_params.get("formato") == "xlsx":
        return _xlsx(RV.excel(e, datos), f"{datos['reporte']}-{e.nit}-{desde}-{hasta}")
    return Response(datos)
