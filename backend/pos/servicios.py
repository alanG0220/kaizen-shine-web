"""Operación del POS: turnos, pre-cuentas, selecciones, comandas, cierre, DIAN, asiento y consumo."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from empresas.models import Impuesto
from inventario.recetas import convertir

from .models import (
    Comanda, ConsumoInventario, Impresora, LineaVenta, Mesa, Modo, MovimientoCaja, MovimientoVenta, OpcionSeleccion, Pago,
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


def _peso(v):
    """Al peso: la propina y el recargo por % no dejan centavos (el datáfono y la caja no los manejan)."""
    return Decimal(v).quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(CENTAVO)


# ====================================================================== turnos
def turno_abierto(punto, usuario):
    return Turno.objects.filter(punto_venta=punto, cajero=usuario, estado=Turno.Estado.ABIERTO).first()


def abrir_turno(punto: PuntoVenta, usuario, base_inicial=CERO):
    if turno_abierto(punto, usuario):
        raise ErrorPOS("Ya tiene un turno abierto en este punto de venta.")
    return Turno.objects.create(punto_venta=punto, cajero=usuario, base_inicial=base_inicial)


def cierre_programado(turno):
    """Hora en que debió cerrarse el turno según el horario del punto (sin horario: 24 horas después de abrir)."""
    punto = turno.punto_venta
    if not punto.hora_cierre:
        return turno.abierto + timedelta(hours=24)
    abierto = timezone.localtime(turno.abierto)
    dia = abierto.date()
    # Si abrió en la madrugada antes de la apertura, pertenece a la jornada del día anterior.
    if punto.hora_apertura and abierto.time() < punto.hora_apertura and punto.hora_cierre < punto.hora_apertura:
        dia -= timedelta(days=1)
    cierre = timezone.make_aware(datetime.combine(dia, punto.hora_cierre), abierto.tzinfo)
    if punto.hora_apertura and punto.hora_cierre <= punto.hora_apertura:
        cierre += timedelta(days=1)
    return cierre + timedelta(hours=1)  # una hora de gracia para el arqueo


def turnos_vencidos(empresa):
    """Turnos que siguen abiertos después del cierre de su jornada: la caja se cuadra cada día."""
    ahora = timezone.now()
    abiertos = Turno.objects.filter(punto_venta__empresa=empresa, estado=Turno.Estado.ABIERTO).select_related("punto_venta")
    return Turno.objects.filter(pk__in=[t.pk for t in abiertos if cierre_programado(t) < ahora])


def movimiento_caja(turno, tipo, valor, motivo, usuario):
    if turno.estado != Turno.Estado.ABIERTO:
        raise ErrorPOS("El turno está cerrado.")
    if not motivo.strip():
        raise ErrorPOS("Todo ingreso o retiro de efectivo necesita su motivo.")
    return MovimientoCaja.objects.create(turno=turno, tipo=tipo, valor=valor, motivo=motivo, usuario=usuario)


# El dinero entra al cobrar, aunque la DIAN rechace o aún no reciba el documento.
COBRADAS = ["CER", "ENV", "REC"]


def efectivo_esperado(turno):
    efectivo = sum((p.valor for p in Pago.objects.filter(venta__turno=turno, forma=Pago.Forma.EFECTIVO,
                                                        venta__estado__in=COBRADAS)), CERO)
    cambios = sum((v.cambio for v in turno.ventas.filter(estado__in=COBRADAS)), CERO)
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


def informe_turno(turno: Turno):
    """
    Informe final de caja: ventas del turno, totales por forma de pago, ingresos y retiros, y arqueo.
    Es lo que revisa el administrador y luego recibe contabilidad.
    """
    ventas = list(turno.ventas.exclude(estado=Venta.Estado.ABIERTA).prefetch_related("pagos__forma_pago").order_by("creada"))
    validas = [v for v in ventas if v.estado != Venta.Estado.ANULADA]
    suma = lambda campo: sum((getattr(v, campo) for v in validas), CERO)

    por_forma = defaultdict(lambda: {"cantidad": 0, "valor": CERO})
    por_cuenta = defaultdict(lambda: CERO)
    for v in validas:
        for p in v.pagos.all():
            clave = (p.get_forma_display(), p.tipo or "")
            por_forma[clave]["cantidad"] += 1
            por_forma[clave]["valor"] += p.valor
            por_cuenta[p.forma_pago.nombre if p.forma_pago else "Sin cuenta"] += p.valor
    cambios = suma("cambio")
    efectivo = sum((d["valor"] for (f, _), d in por_forma.items() if f == Pago.Forma.EFECTIVO.label), CERO)
    movimientos = list(turno.movimientos.select_related("usuario").order_by("creado"))
    ingresos = sum((m.valor for m in movimientos if m.tipo == "ING"), CERO)
    retiros = sum((m.valor for m in movimientos if m.tipo == "RET"), CERO)
    esperado = turno.efectivo_esperado if turno.efectivo_esperado is not None else efectivo_esperado(turno)
    persona = lambda u: (u.get_full_name() or u.get_username()) if u else ""

    return {
        "turno": {
            "id": turno.id, "punto": turno.punto_venta.nombre, "cajero": persona(turno.cajero),
            "abierto": turno.abierto, "cerrado": turno.cerrado, "estado": turno.estado,
            "estado_nombre": turno.get_estado_display(), "observacion_cierre": turno.observacion_cierre,
            "revisado_por": persona(turno.revisado_por), "revisado": turno.revisado, "nota_revision": turno.nota_revision,
            "recibido_por": persona(turno.recibido_por), "recibido": turno.recibido,
        },
        "ventas": [{
            "id": v.id, "numero": v.numero, "hora": v.creada, "canal": v.get_canal_display(), "mesa": v.mesa,
            "estado": v.get_estado_display(), "anulada": v.estado == Venta.Estado.ANULADA, "total": v.total,
            "propina": v.propina, "pagos": ", ".join(f"{p.get_forma_display()}{' ' + p.tipo if p.tipo else ''} {_pesos(p.valor)}"
                                                      for p in v.pagos.all()),
        } for v in ventas],
        "resumen": {
            "cantidad": len(validas), "anuladas": len(ventas) - len(validas),
            "personas": sum(v.personas for v in validas if v.mesa_ref_id),
            "rechazadas_dian": sum(1 for v in validas if v.estado == Venta.Estado.RECHAZADA),
            "pendientes_dian": sum(1 for v in validas if v.estado == Venta.Estado.CERRADA),
            "base": suma("base"), "inc": suma("inc"), "iva": suma("iva"), "propinas": suma("propina"),
            "recargos_domicilio": suma("recargo_domicilio"),
            "recargos_domicilio_propio": sum((v.recargo_domicilio for v in validas if domicilio_propio(v)), CERO),
            "recargos_domicilio_terceros": sum((v.recargo_domicilio for v in validas if not domicilio_propio(v)), CERO),
            "total": suma("total"),
        },
        "formas_pago": [{"forma": f, "tipo": t, **d} for (f, t), d in sorted(por_forma.items())],
        "por_cuenta": [{"cuenta": c, "valor": v} for c, v in sorted(por_cuenta.items())],
        "movimientos": [{"tipo": m.get_tipo_display(), "valor": m.valor, "motivo": m.motivo, "usuario": persona(m.usuario),
                         "hora": m.creado} for m in movimientos],
        "arqueo": {
            "base_inicial": turno.base_inicial, "ventas_efectivo": efectivo, "cambios": cambios,
            "ingresos": ingresos, "retiros": retiros, "esperado": esperado,
            "contado": turno.efectivo_contado, "diferencia": turno.diferencia,
        },
    }


def revisar_turno(turno: Turno, usuario, nota=""):
    """El administrador revisa el informe de caja; queda listo para contabilidad."""
    if turno.estado != Turno.Estado.CERRADO:
        raise ErrorPOS("Solo se revisan turnos cerrados que no hayan sido revisados.")
    if turno.diferencia and not nota.strip():
        raise ErrorPOS("La caja tiene diferencia: escriba la explicación antes de darla por revisada.")
    turno.estado, turno.revisado_por, turno.revisado, turno.nota_revision = Turno.Estado.REVISADO, usuario, timezone.now(), nota
    turno.save()
    return turno


def recibir_turno(turno: Turno, usuario):
    """Contabilidad recibe el turno ya revisado por el administrador."""
    if turno.estado != Turno.Estado.REVISADO:
        raise ErrorPOS("Contabilidad recibe el turno después de la revisión del administrador.")
    turno.estado, turno.recibido_por, turno.recibido = Turno.Estado.CONTABILIZADO, usuario, timezone.now()
    turno.save()
    return turno


# ====================================================================== pre-cuenta
def nueva_venta(punto: PuntoVenta, usuario, canal=Venta.Canal.MESA, mesa="", mesero=None, mesa_ref=None, personas=1):
    turno = turno_abierto(punto, usuario)
    if turno is None:
        raise ErrorPOS("Abra un turno antes de vender.")
    if mesa_ref is not None:
        if mesa_ref.punto_venta_id != punto.id or not mesa_ref.activa:
            raise ErrorPOS("La mesa no es de este punto de venta.")
        if mesa_ref.cuentas.filter(estado=Venta.Estado.ABIERTA).exists():
            raise ErrorPOS(f"La {mesa_ref.nombre} ya está ocupada.")
        canal, mesa = Venta.Canal.MESA, mesa_ref.nombre
    return Venta.objects.create(punto_venta=punto, turno=turno, canal=canal, mesa=mesa, mesero=mesero or usuario,
                                mesa_ref=mesa_ref, personas=max(int(personas or 1), 1),
                                propina_modo=Modo.PORCENTAJE if punto.es_restaurante else Modo.NINGUNO)


@transaction.atomic
def agregar(venta: Venta, item, cantidad=1, opciones=(), observaciones="", precio=None, validar=True):
    """
    Agrega un ítem de la carta validando sus selecciones (obligatorias, mínimo y máximo).
    Las órdenes de plataformas llegan ya cerradas: traen su propio precio y no se revalidan las selecciones.
    """
    if venta.estado != Venta.Estado.ABIERTA:
        raise ErrorPOS("La cuenta ya está cerrada.")
    if item.empresa_id != venta.punto_venta.empresa_id or not item.activo:
        raise ErrorPOS("El ítem no está en la carta de esta empresa.")
    elegidas = list(OpcionSeleccion.objects.filter(pk__in=opciones).select_related("grupo"))
    grupos = {s.grupo_id: s.grupo for s in item.selecciones.select_related("grupo")}
    for o in elegidas:
        if o.grupo_id not in grupos:
            raise ErrorPOS(f"«{o.nombre}» no es una selección de {item.nombre}.")
    for g in (grupos.values() if validar else ()):
        n = sum(1 for o in elegidas if o.grupo_id == g.id)
        minimo = max(g.minimo, 1 if g.obligatorio else 0)
        if n < minimo:
            raise ErrorPOS(f"Elija {'una opción' if minimo == 1 else f'{minimo} opciones'} en «{g.nombre}».")
        if g.maximo and n > g.maximo:
            raise ErrorPOS(f"En «{g.nombre}» se pueden elegir máximo {g.maximo}.")
    inc, iva = item.impuesto(venta.canal)
    linea = LineaVenta.objects.create(
        venta=venta, item=item, descripcion=item.nombre, cantidad=Decimal(cantidad),
        precio_unitario=item.precio_en(venta.punto_venta, venta.canal) if precio is None else Decimal(precio),
        tarifa_inc=inc, tarifa_iva=iva, observaciones=observaciones,
    )
    SeleccionLinea.objects.bulk_create([  # con precio de plataforma, el precio ya trae las selecciones
        SeleccionLinea(linea=linea, opcion=o, ajuste_precio=o.ajuste_precio if precio is None else CERO) for o in elegidas])
    return linea


@transaction.atomic
def abrir_mesa(mesa: Mesa, usuario, item, opciones=(), personas=1, observaciones="", cantidad=1):
    """La mesa se ocupa con la primera orden: crea la cuenta y agrega el producto en un solo paso."""
    venta = nueva_venta(mesa.punto_venta, usuario, mesa_ref=mesa, personas=personas)
    agregar(venta, item, cantidad, opciones, observaciones)
    return venta


def mesas(punto: PuntoVenta):
    """Mapa de mesas: libres u ocupadas, con la cuenta abierta, personas y desde cuándo."""
    abiertas = {v.mesa_ref_id: v for v in punto.ventas.filter(estado=Venta.Estado.ABIERTA, mesa_ref__isnull=False)}
    return [(m, abiertas.get(m.id)) for m in punto.mesas.filter(activa=True).select_related("zona")]


def quitar(venta: Venta, linea_id):
    """Quita una línea de la pre-cuenta. Lo que ya salió a cocina no se borra: se anula con nota."""
    if venta.estado != Venta.Estado.ABIERTA:
        raise ErrorPOS("La cuenta ya está cerrada.")
    linea = venta.lineas.filter(pk=linea_id).first()
    if linea is None:
        raise ErrorPOS("La línea no está en esta cuenta.")
    if linea.comanda_id is not None:
        raise ErrorPOS("Ese producto ya se envió a cocina; para quitarlo se necesita la autorización del administrador.")
    linea.delete()
    if venta.mesa_ref_id and not venta.lineas.exists():
        venta.delete()  # sin órdenes, la mesa vuelve a quedar libre
        return None
    return venta


def cuentas_abiertas(punto: PuntoVenta):
    return punto.ventas.filter(estado=Venta.Estado.ABIERTA).order_by("creada")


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
            t.propina = _peso(t.base * pct / 100)
        elif venta.propina_modo == Modo.VALOR:
            t.propina = _r(venta.propina_valor or 0)
    if venta.canal == Venta.Canal.DOMICILIO:
        modo = venta.recargo_modo or punto.recargo_domicilio_modo
        valor = venta.recargo_valor if venta.recargo_valor is not None else punto.recargo_domicilio
        if modo == Modo.PORCENTAJE:
            t.recargo_domicilio = _peso(t.base * valor / 100)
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


def domicilio_propio(venta):
    """El recargo es ingreso del negocio si el domiciliario es propio; si es un tercero, va a la cuenta 28."""
    return (venta.domicilio_por or venta.punto_venta.domicilio_por_defecto) == "PRO"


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
    if domicilio_propio(venta):
        m(punto.cuenta_domicilio_propio_id, "Recargo de domicilio (domiciliario propio)", credito=t.recargo_domicilio)
    else:
        m(punto.cuenta_recargo_domicilio_id, "Recargo de domicilio (para terceros)", credito=t.recargo_domicilio)
    costo = sum((c.costo for c in consumos), CERO)
    for c in consumos:
        m(c.producto.cuenta_inventario_id or punto.cuenta_inventario_id, f"Inventario {c.producto.producto.nombre}", credito=c.costo)
    if costo:
        m(punto.cuenta_costo_id, "Costo de ventas por receta", debito=costo)
    return movs, avisos


def tomar_numero(punto: PuntoVenta):
    """
    Toma el siguiente número de la resolución DIAN del punto en el momento del pago.
    Las pre-cuentas de las mesas no consumen numeración. Devuelve (resolución, número, aviso).
    """
    from facturacion_electronica.models import ResolucionNumeracion

    if punto.resolucion_id is None:
        raise ErrorPOS(f"El punto «{punto.nombre}» no tiene resolución de numeración DIAN: configúrela antes de facturar.")
    r = ResolucionNumeracion.objects.select_for_update().get(pk=punto.resolucion_id)
    hoy = timezone.localdate()
    if not r.activa:
        raise ErrorPOS(f"La resolución {r.numero_resolucion} está inactiva.")
    if not (r.vigencia_desde <= hoy <= r.vigencia_hasta):
        raise ErrorPOS(f"La resolución {r.numero_resolucion} no está vigente (vigencia {r.vigencia_desde:%d/%m/%Y} a "
                       f"{r.vigencia_hasta:%d/%m/%Y}). Solicite una nueva en la DIAN.")
    siguiente = max(r.consecutivo_actual, r.desde - 1) + 1
    if siguiente > r.hasta:
        raise ErrorPOS(f"Se agotó el rango de la resolución {r.numero_resolucion} ({r.prefijo}{r.desde} a {r.prefijo}{r.hasta}).")
    r.consecutivo_actual = siguiente
    r.save(update_fields=["consecutivo_actual"])
    aviso = ""
    quedan, dias = r.hasta - siguiente, (r.vigencia_hasta - hoy).days
    if quedan <= 100 or dias <= 30:
        aviso = (f"Resolución {r.numero_resolucion}: quedan {quedan} números y vence en {dias} días. "
                 "Solicite la nueva numeración en la DIAN.")
    return r, f"{r.prefijo}{siguiente}", aviso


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
    for p in pagos:
        if p["forma"] == Pago.Forma.TARJETA:
            if not p.get("referencia"):
                raise ErrorPOS("Los pagos con tarjeta necesitan el número de voucher.")
            # Solo importa si es crédito o débito; la franquicia y el datáfono no se discriminan.
            tipo = (p.get("tipo") or "").strip().lower().replace("é", "e")
            p["tipo"] = {"credito": "Crédito", "debito": "Débito"}.get(tipo)
            if p["tipo"] is None:
                raise ErrorPOS("Indique si la tarjeta es crédito o débito.")
    if otros > t.total:
        raise ErrorPOS("Tarjetas y pagos en línea no pueden superar el total: solo el efectivo da cambio.")
    if efectivo + otros < t.total:
        raise ErrorPOS(f"Faltan {_pesos(t.total - efectivo - otros)} por pagar.")
    venta.cambio = efectivo + otros - t.total

    punto = venta.punto_venta
    venta.resolucion, venta.numero, aviso_rango = tomar_numero(punto)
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
    if aviso_rango:
        avisos.insert(0, aviso_rango)
    MovimientoVenta.objects.bulk_create(movs)
    from contabilidad.origenes import publicar  # si la empresa lleva la contabilidad en Kaizen

    publicar(f"pos.venta:{venta.pk}", usuario)

    respuesta = _enviador().enviar(venta, t)
    venta.estado = Venta.Estado.ENVIADA if respuesta.aceptado else (
        Venta.Estado.RECHAZADA if respuesta.rechazado else Venta.Estado.CERRADA)
    venta.cude, venta.respuesta_dian = respuesta.cude, respuesta.mensaje[:300]
    venta.save(update_fields=["estado", "cude", "respuesta_dian"])
    return venta, t, avisos
