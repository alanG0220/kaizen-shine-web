"""Cliente DIAN de prueba: simula el listado y la descarga sin conectarse a internet."""
from pathlib import Path

from .cliente import ClienteDIAN, DocumentoRecibido, ErrorDIAN, TokenInvalido

XML_EJEMPLO = (Path(__file__).resolve().parents[1] / "tests" / "datos" / "factura_ejemplo.xml").read_bytes()
TOKEN_VALIDO = "token-de-prueba-123"


class ClienteDIANFalso(ClienteDIAN):
    def listar_recibidos(self, desde, hasta):
        if self._token != TOKEN_VALIDO:
            raise TokenInvalido(self.ocultar(f"Token rechazado: {self._token}"))
        return [
            DocumentoRecibido(cufe="cufe-ejemplo-0001", prefijo="FEV", folio="1234", nit_emisor="900123456",
                              nombre_emisor="DISTRIBUIDORA DE CARNES EJEMPLO SAS", nit_receptor="901000111", total=169000),
            DocumentoRecibido(cufe="cufe-sin-xml", prefijo="ABC", folio="99", nit_emisor="800999888",
                              nombre_emisor="OTRO PROVEEDOR", nit_receptor="901000111", total=50000),
        ]

    def descargar_xml(self, cufe):
        if cufe == "cufe-ejemplo-0001":
            return XML_EJEMPLO
        raise ErrorDIAN(f"XML no disponible para {cufe[:12]}…")
