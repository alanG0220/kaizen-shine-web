"""
Órdenes de plataformas de domicilios (Rappi, DiDi Food, agregadores…).

Cada plataforma se conecta con un *conector* que traduce sus órdenes a OrdenExterna. Desde ahí el
proceso es el mismo para todas: se crea la cuenta de domicilio (domiciliario de tercero), se cruzan
los SKU con los códigos de la carta, se envía a cocina y, si ya se pagó en la app, se factura con la
resolución DIAN contra la cuenta por cobrar a la plataforma. Una orden nunca se registra dos veces.

Los conectores reales se activan cuando la plataforma entregue credenciales y certifique la
integración (Rappi exige certificación; DiDi Food suele conectarse a través de agregadores).
"""
from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from . import servicios as S
from .models import Domicilio, ItemCarta, Modo, OpcionSeleccion, Plataforma, Turno, Venta


@dataclass
class LineaExterna:
    sku: str
    cantidad: Decimal
    precio_unitario: Decimal  # lo que cobró la plataforma, con impuestos
    nombre: str = ""
    selecciones: list = field(default_factory=list)  # nombres de las opciones elegidas
    observaciones: str = ""


@dataclass
class OrdenExterna:
    id: str
    lineas: list
    cliente: str = ""
    pagada_en_plataforma: bool = True
    total: Decimal | None = None
    notas: str = ""


class Conector:
    """Interfaz que implementa cada plataforma."""

    def __init__(self, integracion):
        self.integracion = integracion

    def ordenes_nuevas(self):
        """Órdenes nuevas como lista de OrdenExterna."""
        raise NotImplementedError

    def confirmar(self, orden_id, aceptada=True, motivo=""):
        """Avisa a la plataforma si la orden se aceptó o se rechazó (DiDi Food exige aceptar en 5 minutos)."""


class ConectorPendiente(Conector):
    def ordenes_nuevas(self):
        raise S.ErrorPOS(f"La conexión con {self.integracion.get_plataforma_display()} aún no está activa: "
                         "requiere las credenciales y la certificación de la plataforma.")


CONECTORES = {p.value: "pos.plataformas.ConectorPendiente" for p in Plataforma}


def conector_de(integracion):
    ruta = {**CONECTORES, **getattr(settings, "POS_CONECTORES_DOMICILIO", {})}[integracion.plataforma]
    return import_string(ruta)(integracion)


def _opciones(item, nombres):
    """Las selecciones llegan por nombre: se cruzan con las de la carta; lo que no cruza va a observaciones."""
    disponibles = {o.nombre.strip().lower(): o for o in
                   OpcionSeleccion.objects.filter(grupo__items__item=item)}
    elegidas, sueltas = [], []
    for n in nombres:
        o = disponibles.get(str(n).strip().lower())
        elegidas.append(o.id) if o else sueltas.append(str(n))
    return elegidas, sueltas


@transaction.atomic
def recibir_orden(integracion, orden: OrdenExterna, usuario):
    """Registra la orden en el POS. Devuelve (venta, nueva, avisos)."""
    ya = Venta.objects.filter(integracion=integracion, orden_externa=orden.id).first()
    if ya:
        return ya, False, []
    punto = integracion.punto_venta
    turno = Turno.objects.filter(punto_venta=punto, estado=Turno.Estado.ABIERTO).order_by("abierto").first()
    if turno is None:
        raise S.ErrorPOS(f"No hay un turno abierto en {punto.nombre} para recibir la orden {orden.id}.")
    carta = {i.codigo.strip().upper(): i for i in ItemCarta.objects.filter(empresa=punto.empresa, activo=True) if i.codigo}
    sin_cruzar = sorted({l.sku for l in orden.lineas if str(l.sku).strip().upper() not in carta})
    if sin_cruzar:
        raise S.ErrorPOS(f"Orden {orden.id}: los SKU {', '.join(sin_cruzar)} no coinciden con ningún código de la carta.")
    venta = Venta.objects.create(
        punto_venta=punto, turno=turno, canal=Venta.Canal.DOMICILIO, mesero=usuario,
        mesa=f"{integracion.get_plataforma_display()} #{orden.id}" + (f" · {orden.cliente}" if orden.cliente else ""),
        propina_modo=Modo.NINGUNO, recargo_modo=Modo.NINGUNO,  # el domicilio lo cobra y lo presta la plataforma
        domicilio_por=Domicilio.TERCERO, integracion=integracion, orden_externa=orden.id)
    for l in orden.lineas:
        item = carta[str(l.sku).strip().upper()]
        elegidas, sueltas = _opciones(item, l.selecciones)
        notas = "; ".join(filter(None, [l.observaciones, ", ".join(sueltas)]))
        S.agregar(venta, item, l.cantidad, elegidas, notas[:200], precio=l.precio_unitario, validar=False)
    S.enviar_comandas(venta)
    avisos = []
    total = S.calcular(venta).total
    if orden.total is not None and abs(Decimal(orden.total) - total) >= 1:
        avisos.append(f"Orden {orden.id}: la plataforma reporta {S._pesos(orden.total)} y el sistema calcula {S._pesos(total)}.")
    if orden.pagada_en_plataforma:
        if integracion.forma_pago_id is None:
            avisos.append(f"Orden {orden.id}: falta la cuenta por cobrar de {integracion}; queda abierta para cobrarla en caja.")
        else:
            venta, _, mas = S.cerrar(venta, [{
                "forma": "LIN", "tipo": integracion.get_plataforma_display(), "referencia": orden.id,
                "valor": total, "forma_pago": integracion.forma_pago}], usuario)
            avisos += mas
    return venta, True, avisos


def sincronizar(integracion, usuario):
    """Descarga las órdenes nuevas de la plataforma, las registra y le confirma cada una."""
    conector = conector_de(integracion)
    resultado = {"recibidas": 0, "repetidas": 0, "rechazadas": [], "avisos": []}
    for orden in conector.ordenes_nuevas():
        try:
            _, nueva, avisos = recibir_orden(integracion, orden, usuario)
        except S.ErrorPOS as e:
            conector.confirmar(orden.id, aceptada=False, motivo=str(e))
            resultado["rechazadas"].append(str(e))
            continue
        conector.confirmar(orden.id, aceptada=True)
        resultado["recibidas" if nueva else "repetidas"] += 1
        resultado["avisos"] += avisos
    integracion.ultima_sincronizacion = timezone.now()
    integracion.save(update_fields=["ultima_sincronizacion"])
    return resultado
