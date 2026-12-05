"""API del POS (módulo POS). Todo se limita a la empresa activa (X-Empresa)."""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from empresas.models import FormaPago
from empresas.modulos import POS, ConModulo
from empresas.tenancy import ConEmpresaActiva, empresa_activa, rol_en

from . import servicios as S
from . import plataformas as PL
from .models import (
    CategoriaCarta, Comanda, Domicilio, Impresora, IntegracionDomicilios, ItemCarta, Mesa, Modo, PrecioLista, PuntoVenta,
    Turno, Venta,
)

PERMISOS = [ConEmpresaActiva, ConModulo(POS)]
ADMINISTRA = ("ADM",)  # revisa la caja
CONTABILIDAD = ("ADM", "CON")  # audita y recibe los turnos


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
        "mesa": v.mesa, "mesa_id": v.mesa_ref_id, "personas": v.personas, "abierta": v.creada, "propina_modo": v.propina_modo, "propina_valor": v.propina_valor,
        "recargo_modo": v.recargo_modo, "recargo_valor": v.recargo_valor, "cambio": v.cambio,
        "domicilio_por": v.domicilio_por or v.punto_venta.domicilio_por_defecto,
        "plataforma": v.integracion.get_plataforma_display() if v.integracion_id else "", "orden_externa": v.orden_externa,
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
    precios = {}
    for p in PrecioLista.objects.filter(lista__empresa=e, lista__activa=True).values("item_id", "lista_id", "precio"):
        precios.setdefault(p["item_id"], {})[p["lista_id"]] = p["precio"]
    return Response({
        "puntos": [{"id": p.id, "nombre": p.nombre, "facturacion": p.facturacion, "es_restaurante": p.es_restaurante,
                    "propina_sugerida": p.propina_sugerida, "maneja_inventario": p.maneja_inventario,
                    "tiene_mesas": p.mesas.filter(activa=True).exists(),
                    "listas": {"MES": p.lista_mesa_id, "BAR": p.lista_mesa_id, "LLE": p.lista_llevar_id,
                               "DOM": p.lista_domicilio_id}}
                   for p in PuntoVenta.objects.filter(empresa=e, activo=True)],
        "categorias": [{"id": c.id, "nombre": c.nombre} for c in CategoriaCarta.objects.filter(empresa=e)],
        "items": [{"id": i.id, "nombre": i.nombre, "codigo": i.codigo, "categoria_id": i.categoria_id, "precio": i.precio,
                   "precios": precios.get(i.id, {}), "favorito": i.favorito,
                   "selecciones": [{"id": s.grupo.id, "nombre": s.grupo.nombre, "obligatorio": s.grupo.obligatorio,
                                    "minimo": s.grupo.minimo, "maximo": s.grupo.maximo,
                                    "opciones": [{"id": o.id, "nombre": o.nombre, "ajuste_precio": o.ajuste_precio}
                                                 for o in s.grupo.opciones.all()]}
                                   for s in i.selecciones.all()]} for i in items],
        "formas_pago": [{"id": f.id, "nombre": f.nombre, "por_defecto": f.por_defecto} for f in FormaPago.objects.filter(empresa=e, es_credito=False)],
        "turnos_vencidos": [{"id": t.id, "punto": t.punto_venta.nombre, "cajero": t.cajero.get_username(),
                             "abierto": t.abierto} for t in S.turnos_vencidos(e).select_related("punto_venta", "cajero")],
    })


@api_view(["GET"])
@permission_classes(PERMISOS)
def estado(request, pk):
    """Estado de caja de un punto de venta: el turno abierto del usuario y las cuentas abiertas."""
    punto = _obj(PuntoVenta, request, pk, "empresa")
    t = S.turno_abierto(punto, request.user)

    def resumen(v):
        return {"id": v.id, "canal": v.canal, "canal_nombre": v.get_canal_display(), "mesa": v.mesa,
                "mesa_id": v.mesa_ref_id, "personas": v.personas, "abierta": v.creada,
                "plataforma": v.integracion.get_plataforma_display() if v.integracion_id else "",
                "lineas": v.lineas.count(), "total": S.calcular(v).total,
                "pendientes_cocina": v.lineas.filter(comanda__isnull=True).count()}

    cuentas = [resumen(v) for v in S.cuentas_abiertas(punto)]
    return Response({
        "turno": {"id": t.id, "abierto": t.abierto, "base_inicial": t.base_inicial,
                  "cierre_programado": S.cierre_programado(t)} if t else None,
        "horario": {"apertura": punto.hora_apertura, "cierre": punto.hora_cierre},
        "audita": rol_en(request, punto.empresa) in CONTABILIDAD,
        "cuentas": cuentas,
        "zonas": [z.nombre for z in punto.zonas.filter(activa=True)],
        "mesas": [{"id": m.id, "nombre": m.nombre, "zona": m.zona.nombre if m.zona else "", "capacidad": m.capacidad,
                   "cuenta": next((c for c in cuentas if c["id"] == v.id), None) if v else None}
                  for m, v in S.mesas(punto)],
        "ahora": timezone.now(),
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
    return Response(S.informe_turno(t))


@api_view(["GET"])
@permission_classes(PERMISOS)
def turnos(request):
    """Turnos para auditoría (administrador y contabilidad). ?estado=CER|REV|CON|ABI"""
    e = empresa_activa(request)
    if rol_en(request, e) not in CONTABILIDAD:
        return Response({"error": "Solo el administrador y contabilidad auditan los turnos."}, status=403)
    qs = Turno.objects.filter(punto_venta__empresa=e).select_related("punto_venta", "cajero")
    if request.query_params.get("estado"):
        qs = qs.filter(estado=request.query_params["estado"])
    vencidos = set(S.turnos_vencidos(e).values_list("pk", flat=True))
    return Response([{
        "id": t.id, "punto": t.punto_venta.nombre, "cajero": t.cajero.get_full_name() or t.cajero.get_username(),
        "abierto": t.abierto, "cerrado": t.cerrado, "estado": t.estado, "estado_nombre": t.get_estado_display(),
        "diferencia": t.diferencia, "vencido": t.id in vencidos,
    } for t in qs[:200]])


@api_view(["GET"])
@permission_classes(PERMISOS)
def informe_turno(request, pk):
    """Informe final de caja. El cajero lo ve después de cerrar (arqueo ciego); administrador y contabilidad, siempre."""
    t = _obj(Turno, request, pk)
    audita = rol_en(request, empresa_activa(request)) in CONTABILIDAD
    if not audita and (t.cajero_id != request.user.id or t.estado == Turno.Estado.ABIERTO):
        return Response({"error": "El informe se ve al cerrar el turno."}, status=403)
    return Response(S.informe_turno(t))


@api_view(["POST"])
@permission_classes(PERMISOS)
def revisar_turno(request, pk):
    t = _obj(Turno, request, pk)
    if rol_en(request, empresa_activa(request)) not in ADMINISTRA:
        return Response({"error": "Solo el administrador revisa la caja."}, status=403)
    if t.cajero_id == request.user.id:
        return Response({"error": "Quien cerró el turno no puede revisarlo."}, status=403)
    try:
        S.revisar_turno(t, request.user, request.data.get("nota", ""))
    except S.ErrorPOS as e:
        return _error(e)
    return Response(S.informe_turno(t))


@api_view(["POST"])
@permission_classes(PERMISOS)
def recibir_turno(request, pk):
    t = _obj(Turno, request, pk)
    if rol_en(request, empresa_activa(request)) not in CONTABILIDAD:
        return Response({"error": "Solo contabilidad recibe los turnos."}, status=403)
    try:
        S.recibir_turno(t, request.user)
    except S.ErrorPOS as e:
        return _error(e)
    return Response(S.informe_turno(t))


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
    """
    Abre una cuenta. Para una mesa del salón llega con la primera orden (mesa_id, personas, item, opciones):
    la mesa se ocupa en ese momento. Barra, llevar y domicilio se abren con el nombre del cliente.
    """
    punto = _obj(PuntoVenta, request, request.data.get("punto"), "empresa")
    try:
        if request.data.get("mesa_id"):
            mesa = Mesa.objects.filter(pk=request.data["mesa_id"], punto_venta=punto).first()
            item = ItemCarta.objects.filter(pk=request.data.get("item"), empresa=punto.empresa).first()
            if mesa is None:
                return _error("La mesa no es de este punto de venta.")
            if item is None:
                return _error("La mesa se abre con la primera orden: elija un producto.")
            v = S.abrir_mesa(mesa, request.user, item, request.data.get("opciones", []), request.data.get("personas") or 1,
                             request.data.get("observaciones", ""))
        else:
            v = S.nueva_venta(punto, request.user, request.data.get("canal") or Venta.Canal.BARRA, request.data.get("mesa", ""))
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


@api_view(["POST"])
@permission_classes(PERMISOS)
def quitar(request, pk):
    v = _obj(Venta, request, pk)
    try:
        quedo = S.quitar(v, request.data.get("linea"))
    except S.ErrorPOS as e:
        return _error(e)
    return Response(_venta_json(v) if quedo else {"liberada": True})


class AjusteEntrada(serializers.Serializer):
    propina_modo = serializers.ChoiceField(choices=Modo.choices, required=False)
    propina_valor = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True, min_value=0)
    recargo_modo = serializers.ChoiceField(choices=Modo.choices, required=False)
    recargo_valor = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True, min_value=0)
    domicilio_por = serializers.ChoiceField(choices=Domicilio.choices, required=False)
    personas = serializers.IntegerField(required=False, min_value=1, max_value=200)


@api_view(["POST"])
@permission_classes(PERMISOS)
def ajustar(request, pk):
    """Cambia la propina (% o valor, o sin propina), el recargo de domicilio o las personas de la mesa."""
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


# ---------------------------------------------------------------- plataformas de domicilios
@api_view(["GET"])
@permission_classes(PERMISOS)
def plataformas(request):
    """Integraciones con plataformas de domicilios de la empresa y su última sincronización."""
    e = empresa_activa(request)
    return Response([{
        "id": i.id, "plataforma": i.get_plataforma_display(), "punto": i.punto_venta.nombre, "punto_id": i.punto_venta_id,
        "id_tienda": i.id_tienda, "activa": i.activa, "ultima_sincronizacion": i.ultima_sincronizacion,
        "lista_para_cobrar": i.forma_pago_id is not None,
    } for i in IntegracionDomicilios.objects.filter(punto_venta__empresa=e).select_related("punto_venta")])


@api_view(["POST"])
@permission_classes(PERMISOS)
def sincronizar_plataforma(request, pk):
    """Descarga las órdenes nuevas de la plataforma y las registra en el POS."""
    i = _obj(IntegracionDomicilios, request, pk)
    if not i.activa:
        return _error("La integración está desactivada.")
    try:
        return Response(PL.sincronizar(i, request.user))
    except S.ErrorPOS as e:
        return _error(e)


# ---------------------------------------------------------------- panel de cocina (KDS)
SIGUIENTE = {Comanda.Estado.PENDIENTE: Comanda.Estado.IMPRESA, Comanda.Estado.IMPRESA: Comanda.Estado.LISTA,
             Comanda.Estado.LISTA: Comanda.Estado.ENTREGADA}


def _comanda_json(c, ahora):
    desde = c.creada
    return {"id": c.id, "venta": c.venta_id, "mesa": c.venta.mesa or c.venta.get_canal_display(), "canal": c.venta.canal,
            "canal_nombre": c.venta.get_canal_display(), "personas": c.venta.personas,
            "mesero": (c.venta.mesero.get_full_name() or c.venta.mesero.get_username()) if c.venta.mesero_id else "",
            "zona": c.impresora.nombre if c.impresora_id else "Sin zona", "zona_id": c.impresora_id,
            "estado": c.estado, "estado_nombre": {"PEN": "Nueva", "IMP": "En preparación", "LIS": "Lista para entregar"}.get(c.estado, c.get_estado_display()),
            "creada": c.creada, "minutos": int((ahora - desde).total_seconds() // 60),
            "lineas": [{"cantidad": l.cantidad.normalize(), "descripcion": l.descripcion, "observaciones": l.observaciones,
                        "selecciones": [s.opcion.nombre for s in l.selecciones.all()]} for l in c.lineas.all()]}


@api_view(["GET"])
@permission_classes(PERMISOS)
def panel_cocina(request):
    """Comandas activas (nuevas, en preparación y listas) de la empresa, de la más antigua a la más nueva.
    ?punto=<id>&zona=<impresora> filtra; las listas se ocultan a los 30 minutos si nadie las marca entregadas."""
    ahora = timezone.now()
    qs = (Comanda.objects.filter(venta__punto_venta__empresa=empresa_activa(request))
          .filter(Q(estado__in=[Comanda.Estado.PENDIENTE, Comanda.Estado.IMPRESA])
                  | Q(estado=Comanda.Estado.LISTA, lista__gte=ahora - timedelta(minutes=30)))
          .exclude(venta__estado=Venta.Estado.ANULADA)
          .select_related("venta__mesero", "impresora").prefetch_related("lineas__selecciones__opcion").order_by("creada"))
    if request.query_params.get("punto"):
        qs = qs.filter(venta__punto_venta_id=request.query_params["punto"])
    if request.query_params.get("zona"):
        qs = qs.filter(impresora_id=request.query_params["zona"])
    zonas = Impresora.objects.filter(punto_venta__empresa=empresa_activa(request), uso=Impresora.Uso.COMANDA, activa=True)
    return Response({"ahora": ahora, "comandas": [_comanda_json(c, ahora) for c in qs[:200]],
                     "zonas": [{"id": z.id, "nombre": z.nombre, "punto": z.punto_venta.nombre} for z in zonas.select_related("punto_venta")]})


@api_view(["POST"])
@permission_classes(PERMISOS)
def comanda_avanzar(request, pk):
    """Cocina: nueva → en preparación → lista. Mesero: lista → entregada. {"estado": opcional para devolver un paso}."""
    c = _obj(Comanda, request, pk, "venta__punto_venta__empresa")
    destino = request.data.get("estado") or SIGUIENTE.get(c.estado)
    if destino not in Comanda.Estado.values:
        return _error("La comanda ya fue entregada.")
    ahora = timezone.now()
    c.estado = destino
    if destino == Comanda.Estado.IMPRESA and not c.impresa:
        c.impresa = ahora
    if destino == Comanda.Estado.LISTA:
        c.lista = ahora
    if destino == Comanda.Estado.ENTREGADA:
        c.entregada = ahora
    c.save()
    return Response(_comanda_json(c, ahora))


@api_view(["GET"])
@permission_classes(PERMISOS)
def tiempos_cocina(request):
    """Tiempo promedio de preparación (de creada a lista) por zona en los últimos 7 días."""
    desde = timezone.now() - timedelta(days=7)
    filas = {}
    for c in Comanda.objects.filter(venta__punto_venta__empresa=empresa_activa(request), lista__gte=desde).select_related("impresora"):
        z = filas.setdefault(c.impresora.nombre if c.impresora_id else "Sin zona", [])
        z.append((c.lista - c.creada).total_seconds() / 60)
    return Response([{"zona": k, "comandas": len(v), "promedio_min": round(sum(v) / len(v), 1), "max_min": round(max(v), 1)}
                     for k, v in sorted(filas.items())])
