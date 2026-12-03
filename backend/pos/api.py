"""API del POS (módulo POS). Todo se limita a la empresa activa (X-Empresa)."""
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from empresas.models import FormaPago
from empresas.modulos import POS, ConModulo
from empresas.tenancy import ConEmpresaActiva, empresa_activa

from . import servicios as S
from .models import CategoriaCarta, Comanda, Impresora, ItemCarta, Modo, PuntoVenta, Turno, Venta

PERMISOS = [ConEmpresaActiva, ConModulo(POS)]


def _obj(modelo, request, pk, campo="punto_venta__empresa"):
    o = modelo.objects.filter(pk=pk, **{campo: empresa_activa(request)}).first()
    if o is None:
        raise NotFound("No encontrado en esta empresa")
    return o


def _error(e):
    return Response({"error": str(e)}, status=400)


def _venta_json(v):
    t = S.calcular(v)
    return {
        "id": v.id, "numero": v.numero, "estado": v.estado, "estado_nombre": v.get_estado_display(), "canal": v.canal,
        "mesa": v.mesa, "propina_modo": v.propina_modo, "propina_valor": v.propina_valor,
        "recargo_modo": v.recargo_modo, "recargo_valor": v.recargo_valor, "cambio": v.cambio,
        "respuesta_dian": v.respuesta_dian,
        "lineas": [{"id": l.id, "descripcion": l.descripcion, "cantidad": l.cantidad, "precio": l.precio_unitario,
                    "observaciones": l.observaciones, "enviada": l.comanda_id is not None,
                    "selecciones": [{"nombre": s.opcion.nombre, "ajuste": s.ajuste_precio} for s in l.selecciones.all()]}
                   for l in v.lineas.prefetch_related("selecciones__opcion")],
        "totales": {"bruto": t.bruto, "base": t.base, "inc": t.inc, "iva": t.iva, "propina": t.propina,
                    "recargo_domicilio": t.recargo_domicilio, "total": t.total},
    }


@api_view(["GET"])
@permission_classes(PERMISOS)
def carta(request):
    """Puntos de venta, carta por categoría con sus selecciones, y alerta de turnos vencidos."""
    e = empresa_activa(request)
    items = ItemCarta.objects.filter(empresa=e, activo=True).prefetch_related("selecciones__grupo__opciones")
    return Response({
        "puntos": [{"id": p.id, "nombre": p.nombre, "facturacion": p.facturacion, "es_restaurante": p.es_restaurante,
                    "propina_sugerida": p.propina_sugerida, "maneja_inventario": p.maneja_inventario}
                   for p in PuntoVenta.objects.filter(empresa=e, activo=True)],
        "categorias": [{"id": c.id, "nombre": c.nombre} for c in CategoriaCarta.objects.filter(empresa=e)],
        "items": [{"id": i.id, "nombre": i.nombre, "codigo": i.codigo, "categoria_id": i.categoria_id, "precio": i.precio,
                   "favorito": i.favorito,
                   "selecciones": [{"id": s.grupo.id, "nombre": s.grupo.nombre, "obligatorio": s.grupo.obligatorio,
                                    "minimo": s.grupo.minimo, "maximo": s.grupo.maximo,
                                    "opciones": [{"id": o.id, "nombre": o.nombre, "ajuste_precio": o.ajuste_precio}
                                                 for o in s.grupo.opciones.all()]}
                                   for s in i.selecciones.all()]} for i in items],
        "formas_pago": [{"id": f.id, "nombre": f.nombre} for f in FormaPago.objects.filter(empresa=e, es_credito=False)],
        "turnos_vencidos": [{"id": t.id, "punto": t.punto_venta.nombre, "cajero": t.cajero.get_username(),
                             "abierto": t.abierto} for t in S.turnos_vencidos(e).select_related("punto_venta", "cajero")],
    })


@api_view(["POST"])
@permission_classes(PERMISOS)
def abrir_turno(request):
    punto = _obj(PuntoVenta, request, request.data.get("punto"), "empresa")
    try:
        t = S.abrir_turno(punto, request.user, request.data.get("base_inicial") or 0)
    except S.ErrorPOS as e:
        return _error(e)
    return Response({"id": t.id, "abierto": t.abierto})


@api_view(["POST"])
@permission_classes(PERMISOS)
def cerrar_turno(request, pk):
    """Arqueo ciego: se envía lo contado; la respuesta trae el esperado y la diferencia."""
    t = _obj(Turno, request, pk)
    if t.cajero_id != request.user.id:
        return Response({"error": "Solo el cajero del turno lo cierra."}, status=403)
    try:
        t = S.cerrar_turno(t, request.data.get("efectivo_contado"), request.data.get("observacion", ""))
    except (S.ErrorPOS, TypeError, ArithmeticError) as e:
        return _error(e)
    return Response({"esperado": t.efectivo_esperado, "contado": t.efectivo_contado, "diferencia": t.diferencia})


@api_view(["POST"])
@permission_classes(PERMISOS)
def movimiento_caja(request, pk):
    t = _obj(Turno, request, pk)
    try:
        m = S.movimiento_caja(t, request.data.get("tipo"), request.data.get("valor"), request.data.get("motivo", ""), request.user)
    except S.ErrorPOS as e:
        return _error(e)
    return Response({"id": m.id})


@api_view(["POST"])
@permission_classes(PERMISOS)
def nueva_venta(request):
    punto = _obj(PuntoVenta, request, request.data.get("punto"), "empresa")
    try:
        v = S.nueva_venta(punto, request.user, request.data.get("canal") or Venta.Canal.MESA, request.data.get("mesa", ""))
    except S.ErrorPOS as e:
        return _error(e)
    return Response(_venta_json(v))


@api_view(["GET"])
@permission_classes(PERMISOS)
def venta(request, pk):
    return Response(_venta_json(_obj(Venta, request, pk)))


@api_view(["POST"])
@permission_classes(PERMISOS)
def agregar(request, pk):
    v = _obj(Venta, request, pk)
    item = ItemCarta.objects.filter(pk=request.data.get("item"), empresa=empresa_activa(request)).first()
    if item is None:
        return _error("El ítem no está en la carta.")
    try:
        S.agregar(v, item, request.data.get("cantidad", 1), request.data.get("opciones", []), request.data.get("observaciones", ""))
    except S.ErrorPOS as e:
        return _error(e)
    return Response(_venta_json(v))


class AjusteEntrada(serializers.Serializer):
    propina_modo = serializers.ChoiceField(choices=Modo.choices, required=False)
    propina_valor = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True, min_value=0)
    recargo_modo = serializers.ChoiceField(choices=Modo.choices, required=False)
    recargo_valor = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True, min_value=0)


@api_view(["POST"])
@permission_classes(PERMISOS)
def ajustar(request, pk):
    """Cambia la propina (% o valor, o sin propina) o el recargo de domicilio de la cuenta."""
    v = _obj(Venta, request, pk)
    if v.estado != Venta.Estado.ABIERTA:
        return _error("La cuenta ya está cerrada.")
    e = AjusteEntrada(data=request.data)
    e.is_valid(raise_exception=True)
    for campo, valor in e.validated_data.items():
        setattr(v, campo, valor)
    v.save()
    return Response(_venta_json(v))


@api_view(["POST"])
@permission_classes(PERMISOS)
def enviar_comandas(request, pk):
    v = _obj(Venta, request, pk)
    comandas = S.enviar_comandas(v)
    return Response([{"id": c.id, "impresora": c.impresora.nombre if c.impresora else "Sin impresora asignada"} for c in comandas])


class PagoEntrada(serializers.Serializer):
    forma = serializers.ChoiceField(choices=["EFE", "TAR", "LIN"])
    valor = serializers.DecimalField(max_digits=14, decimal_places=2)
    tipo = serializers.CharField(required=False, allow_blank=True, max_length=40)
    referencia = serializers.CharField(required=False, allow_blank=True, max_length=60)
    forma_pago = serializers.IntegerField()


@api_view(["POST"])
@permission_classes(PERMISOS)
def cerrar_venta(request, pk):
    """Guarda los pagos, cierra la cuenta y la envía a la DIAN."""
    v = _obj(Venta, request, pk)
    e = PagoEntrada(data=request.data.get("pagos", []), many=True)
    e.is_valid(raise_exception=True)
    formas = {f.id: f for f in FormaPago.objects.filter(empresa=empresa_activa(request))}
    pagos = []
    for p in e.validated_data:
        if p["forma_pago"] not in formas:
            return _error("Forma de pago no encontrada en esta empresa.")
        pagos.append({**p, "forma_pago": formas[p["forma_pago"]]})
    try:
        v, _, avisos = S.cerrar(v, pagos, request.user)
    except S.ErrorPOS as err:
        return _error(err)
    return Response({**_venta_json(v), "avisos": avisos})


# ---------------------------------------------------------------- agente de impresión local
@api_view(["GET"])
@permission_classes(PERMISOS)
def cola_impresion(request, pk):
    """Comandas por imprimir en una impresora (lo consulta el agente local del restaurante)."""
    imp = _obj(Impresora, request, pk)
    return Response([{
        "id": c.id, "mesa": c.venta.mesa, "canal": c.venta.get_canal_display(), "creada": c.creada,
        "lineas": [{"cantidad": l.cantidad, "descripcion": l.descripcion, "observaciones": l.observaciones,
                    "selecciones": [s.opcion.nombre for s in l.selecciones.all()]} for l in c.lineas.all()],
    } for c in S.cola_impresion(imp).select_related("venta")])


@api_view(["POST"])
@permission_classes(PERMISOS)
def comanda_impresa(request, pk):
    c = _obj(Comanda, request, pk, "venta__punto_venta__empresa")
    c.estado, c.impresa = Comanda.Estado.IMPRESA, timezone.now()
    c.save(update_fields=["estado", "impresa"])
    return Response({"ok": True})
