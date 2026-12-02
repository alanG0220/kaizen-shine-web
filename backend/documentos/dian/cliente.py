"""
Conexión con la DIAN usando el token de acceso.

Decisión (2 dic 2026): la entrada principal de documentos es la sincronización
con el token de la DIAN; el ZIP queda como respaldo. La firma ya trabajó este
método y rinde más que descargar y subir archivos.

Reglas de seguridad del token:
- Lo pega el usuario en cada sincronización.
- Vive SOLO en memoria mientras dura esa sincronización.
- Nunca se guarda en la base de datos, en archivos, en colas ni en registros (logs).
- Nunca aparece en mensajes de error (se reemplaza por ***).

El cliente real (`ClienteDIANPortal`) lo implementa Mateo con el método que la firma ya
validó. El resto del sistema solo usa esta interfaz, así que cambiar la forma de
conectarse no toca el importador ni las pantallas.
"""
from dataclasses import dataclass
from datetime import date

from django.conf import settings
from django.utils.module_loading import import_string


class ErrorDIAN(Exception):
    """Error de conexión o de respuesta de la DIAN (sin datos sensibles)."""


class TokenInvalido(ErrorDIAN):
    pass


@dataclass
class DocumentoRecibido:
    """Una fila del listado de documentos recibidos (mismo contenido que el Excel de la DIAN)."""

    cufe: str
    tipo: str = ""
    prefijo: str = ""
    folio: str = ""
    fecha: str = ""
    nit_emisor: str = ""
    nombre_emisor: str = ""
    nit_receptor: str = ""
    total: float = 0

    def como_fila(self):
        return {
            "cufe": self.cufe, "tipo": self.tipo, "prefijo": self.prefijo, "folio": self.folio,
            "fecha": self.fecha, "nit_emisor": self.nit_emisor, "nombre_emisor": self.nombre_emisor,
            "nit_receptor": self.nit_receptor, "total": self.total,
        }


class ClienteDIAN:
    """Interfaz. Una instancia por sincronización; el token solo vive aquí."""

    def __init__(self, token: str, nit_receptor: str):
        self._token = token
        self.nit_receptor = nit_receptor

    def listar_recibidos(self, desde: date, hasta: date) -> list[DocumentoRecibido]:
        raise NotImplementedError

    def descargar_xml(self, cufe: str) -> bytes:
        """Devuelve el XML (AttachedDocument o Invoice). Si la DIAN entrega ZIP, devolver el XML interno."""
        raise NotImplementedError

    def cerrar(self):
        self._token = None

    def ocultar(self, texto: str) -> str:
        """Quita el token de cualquier texto antes de mostrarlo o guardarlo."""
        t = str(texto)
        return t.replace(self._token, "***") if self._token else t


class ClienteDIANPortal(ClienteDIAN):
    """
    PENDIENTE (Mateo): implementar con el método que la firma ya usa con el token
    (autenticación con el token, consulta de recibidos por rango de fechas y descarga
    del XML por CUFE). Requisitos:
    - Respetar límites de la DIAN: pausas entre descargas y reintentos con espera.
    - Si la DIAN pide validación humana o rechaza el token, lanzar TokenInvalido sin reintentar.
    - No escribir el token en logs ni en excepciones.
    """

    def listar_recibidos(self, desde, hasta):
        raise ErrorDIAN("La conexión con la DIAN aún no está configurada en este servidor.")

    def descargar_xml(self, cufe):
        raise ErrorDIAN("La conexión con la DIAN aún no está configurada en este servidor.")


def crear_cliente(token: str, nit_receptor: str) -> ClienteDIAN:
    clase = import_string(getattr(settings, "DIAN_CLIENTE", "documentos.dian.cliente.ClienteDIANPortal"))
    return clase(token, nit_receptor)
