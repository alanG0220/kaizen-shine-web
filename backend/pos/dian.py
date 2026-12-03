"""
Envío del documento de la venta a la DIAN (documento equivalente POS o factura electrónica).

Igual que los eventos RADIAN, el envío firmado lo hace un proveedor tecnológico o el conector
propio cuando Kaizen se habilite. Mientras tanto la venta queda CERRADA y en cola: no se pierde
y se envía cuando el conector esté listo. La configuración elige la clase (settings.POS_ENVIADOR).
"""
from dataclasses import dataclass


@dataclass
class Respuesta:
    aceptado: bool = False
    rechazado: bool = False
    cude: str = ""
    mensaje: str = ""


class Enviador:
    def enviar(self, venta, totales) -> Respuesta:  # pragma: no cover - interfaz
        raise NotImplementedError


class EnviadorPendiente(Enviador):
    """Sin conector todavía: deja la venta en cola para enviarla después (tarea de Mateo)."""

    def enviar(self, venta, totales):
        return Respuesta(mensaje="En cola: falta conectar el proveedor tecnológico para enviar a la DIAN.")


class EnviadorFalso(Enviador):
    """Para pruebas: acepta todo y devuelve un CUDE ficticio."""

    def enviar(self, venta, totales):
        return Respuesta(aceptado=True, cude=f"cude-prueba-{venta.numero}", mensaje="Aceptado (simulado)")
