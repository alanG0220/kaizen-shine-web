"""Operación del POS: turnos, pre-cuentas, selecciones, comandas, cierre, DIAN, asiento y consumo."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from empresas.models import Impuesto
from inventario.recetas import convertir

from .models import (
    Comanda, ConsumoInventario, Impresora, LineaVenta, Modo, MovimientoCaja, MovimientoVenta, OpcionSeleccion, Pago,
    PuntoVenta, RutaImpresion, SeleccionLinea, Turno, Venta,
)

CERO = Decimal("0")
CENTAVO = Decimal("0.01")


class ErrorPOS(Exception):
    pass


def _pesos(v):
    return "$" + f"{Decimal(v):,.2f}".replace(",", "#").replace(".", ",").replace("#", ".")


def _r(v):
    return Decimal(v).quantize(CENTAVO, rounding=ROUND_HALF_UP)


# ====================================================================== turnos
def turno_abierto(punto, usuario):
    return Turno.objects.filter(punto_venta=punto, cajero=usuario, estado=Turno.Estado.ABIERTO).first()


def abrir_turno(punto: PuntoVenta, usuario, base_inicial=CERO):
    if turno_abierto(punto, usuario):
        raise ErrorPOS("Ya tiene un turno abierto en este punto de venta.")
    return Turno.objects.create(punto_venta=punto, cajero=usuario, base_inicial=base_inicial)


def turnos_vencidos(empresa, horas=24):
    """Turnos abiertos hace más de N horas: no dejan cuadrar la caja por día."""
    limite = timezone.now() - timedelta(hours=horas)
    return Turno.objects.filter(punto_venta__empresa=empresa, estado=Turno.Estado.ABIERTO, abierto__lt=limite)


def movimiento_caja(turno, tipo, valor, motivo, usuario):
    if turno.estado != Turno.Estado.ABIERTO:
        raise ErrorPOS("El turno está cerrado.")
    if not motivo.strip():
        raise ErrorPOS("Todo ingreso o retiro de efectivo necesita su motivo.")
    return MovimientoCaja.objects.create(turno=turno, tipo=tipo, valor=valor, motivo=motivo, usuario=usuario)


def efectivo_esperado(turno):
    efectivo = sum((p.valor for p in Pago.objects.filter(venta__turno=turno, forma=Pago.Forma.EFECTIVO,
                                                        venta__estado__in=["CER", "ENV"])), CERO)
    cambios = sum((v.cambio for v in turno.ventas.filter(estado__in=["CER", "ENV"])), CERO)
    ingresos = sum((m.valor for m in turno.movimientos.filter(tipo="ING")), CERO)
    retiros = sum((m.valor for m in turno.movimientos.filter(tipo="RET")), CERO)
    return turno.base_inicial + efectivo - cambios + ingresos - retiros


@transaction.atomic
def cerrar_turno(turno: Turno, efectivo_contado, observacion=""):
    """Arqueo ciego: el cajero informa lo contado sin ver lo esperado; el sistema calcula la diferencia."""
    if turno.estado != Turno.Estado.ABIERTO:
        raise ErrorPOS("El turno ya está cerrado.")
    if turno.ventas.filter(estado=Venta.Estado.ABIERTA).exists():
        raise ErrorPOS("Hay pre-cuentas abiertas en este turno: ciérrelas o páselas a otro turno.")
    turno.efectivo_esperado = efectivo_esperado(turno)
    turno.efectivo_contado = Decimal(efectivo_contado)
    turno.diferencia = turno.efectivo_contado - turno.efectivo_esperado
    turno.observacion_cierre = observacion
    turno.estado, turno.cerrado = Turno.Estado.CERRADO, timezone.now()
    turno.save()
    return turno


# ====================================================================== pre-cuenta
def nueva_venta(punto: PuntoVenta, usuario, canal=Venta.Canal.MESA, mesa="", mesero=None):
    turno = turno_abierto(punto, usuario)
    if turno is None:
        raise ErrorPOS("Abra un turno antes de vender.")
    return Venta.objects.create(punto_venta=punto, turno=turno, canal=canal, mesa=mesa, mesero=mesero or usuario,
                                propina_modo=Modo.PORCENTAJE if punto.es_restaurante else Modo.NINGUNO)


@transaction.atomic
def agregar(venta: Venta, item, cantidad=1, opciones=(), observaciones=""):
    """Agrega un ítem de la carta validando sus selecciones (obligatorias, mínimo y máximo)."""
    if venta.estado != Venta.Estado.ABIERTA:
        raise ErrorPOS("La cuenta ya está cerrada.")
    if item.empresa_id != venta.punto_venta.empresa_id or not item.activo:
        raise ErrorPOS("El ítem no está en la carta de esta empresa.")
    elegidas = list(OpcionSeleccion.objects.filter(pk__in=opciones).select_related("grupo"))
    grupos = {s.grupo_id: s.grupo for s in item.selecciones.select_related("grupo")}
    for o in elegidas:
        if o.grupo_id not in grupos:
            raise ErrorPOS(f"«{o.nombre}» no es una selección de {item.nombre}.")
    for g in grupos.values():
        n = sum(1 for o in elegidas if o.grupo_id == g.id)
        minimo = max(g.minimo, 1 if g.obligatorio else 0)
        if n < minimo:
            raise ErrorPOS(f"Elija {'una opción' if minimo == 1 else f'{minimo} opciones'} en «{g.nombre}».")
        if g.maximo and n > g.maximo:
            raise ErrorPOS(f"En «{g.nombre}» se pueden elegir máximo {g.maximo}.")
    linea = LineaVenta.objects.create(
        venta=venta, item=item, descripcion=item.nombre, cantidad=Decimal(cantidad), precio_unitario=item.precio,
        tarifa_inc=item.tarifa_inc, tarifa_iva=item.tarifa_iva, observaciones=observaciones,
    )
    SeleccionLinea.objects.bulk_create([SeleccionLinea(linea=linea, opcion=o, ajuste_precio=o.ajuste_precio) for o in elegidas])
    return linea


@dataclass
class Totales:
    bruto: Decimal = CERO  # precios de carta con impuestos
    base: Decimal = CERO
    inc: Decimal = CERO
    iva: Decimal = CERO
    propina: Decimal = CERO
    recargo_domicilio: Decimal = CERO
    total: Decimal = CERO
    por_tarifa: dict = field(default_factory=dict)  # {("INC", 8): base}


def calcular(venta: Venta) -> Totales:
    """
    Los precios de carta incluyen impuestos: base = precio / (1 + tarifa).
    Propina (solo restaurantes) y recargo de domicilio se calculan sobre la base sin impuestos.
    """
    t = Totales()
    for l in venta.lineas.prefetch_related("selecciones"):
        bruto = (l.precio_unitario + sum((s.ajuste_precio for s in l.selecciones.all()), CERO)) * l.cantidad
        tarifa = l.tarifa_inc or l.tarifa_iva
        impuesto = _r(bruto - bruto / (1 + tarifa / 100)) if tarifa else CERO
        base = _r(bruto) - impuesto
        t.bruto += _r(bruto)
        t.base += base
        if l.tarifa_inc:
            t.inc += impuesto
            t.por_tarifa[("INC", l.tarifa_inc)] = t.por_tarifa.get(("INC", l.tarifa_inc), CERO) + impuesto
        elif l.tarifa_iva:
            t.iva += impuesto
            t.por_tarifa[("IVA", l.tarifa_iva)] = t.por_tarifa.get(("IVA", l.tarifa_iva), CERO) + impuesto
    punto = venta.punto_venta
    if punto.es_restaurante:
        if venta.propina_modo == Modo.PORCENTAJE:
            pct = venta.propina_valor if venta.propina_valor is not None else punto.propina_sugerida
            t.propina = _r(t.base * pct / 100)
        elif venta.propina_modo == Modo.VALOR:
            t.propina = _r(venta.propina_valor or 0)
    if venta.canal == Venta.Canal.DOMICILIO:
        modo = venta.recargo_modo or punto.recargo_domicilio_modo
        valor = venta.recargo_valor if venta.recargo_valor is not None else punto.recargo_domicilio
        if modo == Modo.PORCENTAJE:
            t.recargo_domicilio = _r(t.base * valor / 100)
        elif modo == Modo.VALOR:
            t.recargo_domicilio = _r(valor)
    t.total = t.bruto + t.propina + t.recargo_domicilio
    return t


# ====================================================================== comandas
def impresora_de(punto, item):
    ruta = RutaImpresion.objects.filter(punto_venta=punto, categoria_id=item.categoria_id).select_related("impresora").first()
    return ruta.impresora if ruta and ruta.impresora.activa else None


@transaction.atomic
def enviar_comandas(venta: Venta):
    """Agrupa lo que no se ha enviado por impresora de su categoría (bar, cocina fría, caliente…)."""
    por_impresora = defaultdict(list)
    for l in venta.lineas.filter(comanda__isnull=True).select_related("item"):
        por_impresora[impresora_de(venta.punto_venta, l.item)].append(l)
    comandas = []
    for impresora, lineas in por_impresora.items():
        c = Comanda.objects.create(venta=venta, impresora=impresora)
        LineaVenta.objects.filter(pk__in=[l.pk for l in lineas]).update(comanda=c)
        comandas.append(c)
    return comandas


def cola_impresion(impresora: Impresora):
    """Lo que el agente de impresión local debe imprimir en esta impresora."""
    return Comanda.objects.filter(impresora=impresora, estado=Comanda.Estado.PENDIENTE).prefetch_related("lineas__selecciones__opcion")


# ====================================================================== cierre
def _enviador():
    return import_string(getattr(settings, "POS_ENVIADOR", "pos.dian.EnviadorPendiente"))()


def _consumo(venta):
    """
    Descargue por lo vendido: si el plato se produjo por adelantado (tiene producto resultado) sale ese
    producto terminado; si no, salen los ingredientes de la receta (con sus subrecetas) y los de las selecciones.
    Cada salida queda en el kárdex al costo promedio.
    """
    from inventario.models import MovimientoInventario
    from inventario.produccion import explotar, salida

    totales = defaultdict(lambda: CERO)

    def sumar(productos):
        for p, c in productos.items():
            totales[p] += c

    for l in venta.lineas.select_related("item__receta__producto_resultado", "item__producto__producto__unidad") \
            .prefetch_related("selecciones__opcion"):
        r = l.item.receta
        if r is not None and r.producto_resultado_id:
            totales[r.producto_resultado] += l.cantidad
        elif r is not None:
            sumar(explotar(r, l.cantidad / (r.porciones or 1)))
        else:
            totales[l.item.producto] += l.cantidad
        for s in l.selecciones.all():
            o = s.opcion
            if o.producto_id:
                totales[o.producto] += convertir(o.cantidad, o.unidad, o.producto.producto.unidad) * l.cantidad
            elif o.receta_id and o.receta.rinde_cantidad:
                sumar(explotar(o.receta, convertir(o.cantidad, o.unidad, o.receta.rinde_unidad) / o.receta.rinde_cantidad
                               * l.cantidad))
    consumos = []
    for p, c in totales.items():
        m = salida(p, c, MovimientoInventario.Origen.VENTA, venta.punto_venta.bodega, venta.numero)
        consumos.append(ConsumoInventario(venta=venta, producto=p, cantidad=c.quantize(Decimal("0.0001")), costo=m.costo_total))
    return consumos


def _cuenta_impuesto(empresa, tipo, tarifa):
    imp = Impuesto.objects.filter(empresa=empresa, tipo=tipo, porcentaje=tarifa, activo=True).first()
    return (imp.cuenta_ventas_id or imp.cuenta_id) if imp else None


def _asiento(venta, t, pagos, consumos):
    punto, empresa, avisos, movs = venta.punto_venta, venta.punto_venta.empresa, [], []

    def m(cuenta_id, descripcion, debito=CERO, credito=CERO):
        if (debito or credito) and cuenta_id is None:
            avisos.append(f"Falta la cuenta para: {descripcion}.")
        if debito or credito:
            movs.append(MovimientoVenta(venta=venta, cuenta_id=cuenta_id, descripcion=descripcion, debito=debito,
                                        credito=credito, tercero=venta.cliente))

    for p in pagos:
        valor = p.valor - (venta.cambio if p.forma == Pago.Forma.EFECTIVO else CERO)
        m(p.forma_pago.cuenta_id if p.forma_pago else None, f"{p.get_forma_display()} {p.tipo}".strip(), debito=valor)
    m(punto.cuenta_ingresos_id, "Ingresos por ventas", credito=t.base)
    for (tipo, tarifa), valor in t.por_tarifa.items():
        m(_cuenta_impuesto(empresa, tipo, tarifa), f"{'Impoconsumo' if tipo == 'INC' else 'IVA'} {tarifa.normalize():f} %", credito=valor)
    m(punto.cuenta_propinas_id, "Propina voluntaria (para terceros)", credito=t.propina)
    m(punto.cuenta_recargo_domicilio_id, "Recargo de domicilio", credito=t.recargo_domicilio)
    costo = sum((c.costo for c in consumos), CERO)
    for c in consumos:
        m(c.producto.cuenta_inventario_id or punto.cuenta_inventario_id, f"Inventario {c.producto.producto.nombre}", credito=c.costo)
    if costo:
        m(punto.cuenta_costo_id, "Costo de ventas por receta", debito=costo)
    return movs, avisos


@transaction.atomic
def cerrar(venta: Venta, pagos, usuario):
    """
    Cierra la cuenta: valida los pagos (efectivo, tarjetas y en línea, combinables), calcula el cambio,
    numera, envía el documento a la DIAN, registra el asiento y el consumo de inventario.
    pagos = [{"forma": "EFE"|"TAR"|"LIN", "valor": ..., "tipo": "", "referencia": "", "forma_pago": <FormaPago>}]
    """
    venta = Venta.objects.select_for_update().get(pk=venta.pk)
    if venta.estado != Venta.Estado.ABIERTA:
        raise ErrorPOS("La cuenta ya está cerrada.")
    if not venta.lineas.exists():
        raise ErrorPOS("La cuenta no tiene productos.")
    if venta.turno is None or venta.turno.estado != Turno.Estado.ABIERTO:
        raise ErrorPOS("El turno de esta cuenta no está abierto.")
    t = calcular(venta)
    efectivo = sum((Decimal(p["valor"]) for p in pagos if p["forma"] == Pago.Forma.EFECTIVO), CERO)
    otros = sum((Decimal(p["valor"]) for p in pagos if p["forma"] != Pago.Forma.EFECTIVO), CERO)
    if any(Decimal(p["valor"]) <= 0 for p in pagos):
        raise ErrorPOS("Cada pago debe tener un valor mayor que cero.")
    if any(p["forma"] == Pago.Forma.TARJETA and not p.get("referencia") for p in pagos):
        raise ErrorPOS("Los pagos con tarjeta necesitan el número de voucher.")
    if otros > t.total:
        raise ErrorPOS("Tarjetas y pagos en línea no pueden superar el total: solo el efectivo da cambio.")
    if efectivo + otros < t.total:
        raise ErrorPOS(f"Faltan {_pesos(t.total - efectivo - otros)} por pagar.")
    venta.cambio = efectivo + otros - t.total

    punto = PuntoVenta.objects.select_for_update().get(pk=venta.punto_venta_id)
    punto.ultimo_numero += 1
    punto.save(update_fields=["ultimo_numero"])
    venta.numero = f"{punto.prefijo}{punto.ultimo_numero}"
    venta.base, venta.inc, venta.iva = t.base, t.inc, t.iva
    venta.propina, venta.recargo_domicilio, venta.total = t.propina, t.recargo_domicilio, t.total
    venta.estado, venta.cerrada, venta.cerrada_por = Venta.Estado.CERRADA, timezone.now(), usuario
    venta.save()

    objetos = [Pago(venta=venta, forma=p["forma"], tipo=p.get("tipo", ""), referencia=p.get("referencia", ""),
                    valor=Decimal(p["valor"]), forma_pago=p.get("forma_pago")) for p in pagos]
    Pago.objects.bulk_create(objetos)
    enviar_comandas(venta)
    consumos = _consumo(venta) if punto.maneja_inventario else []
    ConsumoInventario.objects.bulk_create(consumos)
    movs, avisos = _asiento(venta, t, objetos, consumos)
    MovimientoVenta.objects.bulk_create(movs)

    respuesta = _enviador().enviar(venta, t)
    venta.estado = Venta.Estado.ENVIADA if respuesta.aceptado else (
        Venta.Estado.RECHAZADA if respuesta.rechazado else Venta.Estado.CERRADA)
    venta.cude, venta.respuesta_dian = respuesta.cude, respuesta.mensaje[:300]
    venta.save(update_fields=["estado", "cude", "respuesta_dian"])
    return venta, t, avisos
