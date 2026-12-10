"""
Conexión con la DIAN usando el token de acceso.

Decisión (10 dic 2026, revisada con el portal en producción):
- El token trae el LISTADO de recibidos desde «Descargar listados» (/Document/Export). Esa opción del
  portal no tiene verificación humana: exportar y descargar el Excel es un formulario y un enlace normales.
- La consulta de «Documentos recibidos» y la descarga del XML de cada factura sí tienen verificación
  (Cloudflare Turnstile / captcha). Kaizen NO la automatiza ni la evade: esos XML se suben en ZIP.
- Con el listado se causan gastos y servicios a nivel de cuenta; el inventario pide el XML.

Reglas de seguridad del token:
- Lo pega el usuario en cada sincronización (el enlace completo que llega al correo).
- Vive SOLO en memoria mientras dura esa sincronización.
- Nunca se guarda en la base de datos, en archivos, en colas ni en registros (logs).
- Nunca aparece en mensajes de error (se reemplaza por ***).
"""
import time
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import parse_qs, urljoin, urlsplit

from django.conf import settings
from django.utils.module_loading import import_string

HOST = "catalogo-vpfe.dian.gov.co"
BASE = f"https://{HOST}"


class ErrorDIAN(Exception):
    """Error de conexión o de respuesta de la DIAN (sin datos sensibles)."""


class TokenInvalido(ErrorDIAN):
    pass


class VerificacionHumana(ErrorDIAN):
    """La DIAN pidió captcha o verificación: no se evade; se avisa al usuario."""


class XmlNoDisponible(ErrorDIAN):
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
    extra: dict = field(default_factory=dict)  # IVA, INC, retenciones, forma de pago…: tal como vienen

    @classmethod
    def desde_fila(cls, fila):
        basicos = {k: fila.get(k) for k in ("tipo", "prefijo", "folio", "fecha", "nit_emisor", "nombre_emisor",
                                              "nit_receptor", "total") if fila.get(k) is not None}
        return cls(cufe=str(fila["cufe"]).strip(), extra=dict(fila), **basicos)

    def como_fila(self):
        fila = dict(self.extra)
        basicos = {"cufe": self.cufe, "tipo": self.tipo, "prefijo": self.prefijo, "folio": self.folio,
                   "fecha": self.fecha, "nit_emisor": self.nit_emisor, "nombre_emisor": self.nombre_emisor,
                   "nit_receptor": self.nit_receptor, "total": self.total}
        for k, v in basicos.items():
            if v not in ("", None) or k not in fila:  # lo vacío no pisa lo que trae el Excel
                fila[k] = v
        return fila


class ClienteDIAN:
    """Interfaz. Una instancia por sincronización; el token solo vive aquí."""

    descarga_xml = True  # False: el cliente solo trae el listado (los XML se suben en ZIP)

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


def _digitos(v):
    return "".join(c for c in str(v or "").split("-")[0] if c.isdigit())


def leer_enlace(texto: str):
    """Valida el enlace del correo de la DIAN. Devuelve (url, nit, token). Nunca incluye el token en el error."""
    u = urlsplit((texto or "").strip())
    q = parse_qs(u.query)
    nit, token = (q.get("rk") or [""])[0], (q.get("token") or [""])[0]
    if u.scheme != "https" or u.netloc.lower() != HOST or u.path.lower() != "/user/authtoken" or not nit or not token:
        raise TokenInvalido(
            "Pegue el enlace completo que llegó al correo de la DIAN (empieza por https://catalogo-vpfe.dian.gov.co/User/AuthToken…)."
        )
    return u.geturl(), nit, token


class ClienteDIANPortal(ClienteDIAN):
    """
    Entra con el enlace del token y descarga el listado de recibidos desde «Descargar listados».
    - Una exportación por sincronización, con pausas al esperar el archivo (no sobrecarga el portal).
    - Si la DIAN pide verificación humana, se detiene y lo dice: no se intenta evadirla.
    - No descarga XML (esa descarga tiene captcha en el portal): los XML se suben en ZIP.
    """

    descarga_xml = False
    ESPERA_SEG = 3
    INTENTOS = 20
    TIMEOUT = 40

    def __init__(self, token, nit_receptor):
        super().__init__(token, nit_receptor)
        self._token_corto = None
        self._http = None

    def ocultar(self, texto):
        t = super().ocultar(texto)
        return t.replace(self._token_corto, "***") if self._token_corto else t

    def cerrar(self):
        if self._http is not None:
            self._http.close()
        self._http, self._token_corto = None, None
        super().cerrar()

    # ------------------------------------------------------------------ HTTP
    def _pedir(self, metodo, url, **kw):
        import requests

        if urlsplit(url).netloc.lower() != HOST:
            raise ErrorDIAN("La DIAN respondió con una dirección inesperada; no se siguió.")
        try:
            r = self._http.request(metodo, url, timeout=self.TIMEOUT, **kw)
        except requests.RequestException as e:
            raise ErrorDIAN(self.ocultar(f"No se pudo conectar con la DIAN: {type(e).__name__}.")) from None
        texto = r.text[:200000] if "html" in r.headers.get("content-type", "") else ""
        # Página de desafío de Cloudflare (no el widget de otras páginas): se detiene y se avisa, no se evade
        if r.status_code in (403, 429, 503) or "/cdn-cgi/challenge-platform/" in texto or "cf-chl-" in texto:
            raise VerificacionHumana(
                "La DIAN pidió verificación humana o limitó las consultas. Descargue el listado en el portal "
                "(«Descargar listados») y súbalo en «Cargar archivos»."
            )
        if "/user/login" in r.url.lower():
            raise TokenInvalido("La DIAN no aceptó el token (vence en 60 minutos y sirve una sola sesión).")
        if r.status_code >= 400:
            raise ErrorDIAN(f"La DIAN respondió con el código {r.status_code}.")
        return r

    def _entrar(self):
        import requests

        url, nit, token = leer_enlace(self._token)
        self._token_corto = token
        if _digitos(nit) != _digitos(self.nit_receptor):
            raise ErrorDIAN(f"El token es del NIT {_digitos(nit)} y la empresa activa es {_digitos(self.nit_receptor)}. "
                            "Genere el token de esta empresa.")
        self._http = requests.Session()
        self._http.headers["User-Agent"] = "Mozilla/5.0 (Kaizen BG contabilidad; +https://kaizengbsas.com)"
        r = self._pedir("GET", url)
        if "/user/login" in r.url.lower():
            raise TokenInvalido("La DIAN no aceptó el token (vence en 60 minutos y sirve una sola sesión).")

    @staticmethod
    def _formulario_exportar(html):
        from lxml import html as H

        arbol = H.fromstring(html)
        forms = [f for f in arbol.forms if (f.get("action") or "").lower().endswith("/document/export")]
        if not forms:
            raise ErrorDIAN("No se encontró «Descargar listados» en el portal de la DIAN (¿cambió la página?).")
        datos = {i.name: (i.value or "") for i in forms[0].inputs if i.name and getattr(i, "type", "") != "submit"}
        if not datos.get("__RequestVerificationToken"):
            raise ErrorDIAN("El formulario de «Descargar listados» cambió: falta su control de seguridad.")
        return datos

    @staticmethod
    def _enlace_listado(html, desde, hasta):
        """Enlace de descarga del listado de recibidos del rango pedido (el más reciente)."""
        from lxml import html as H

        arbol = H.fromstring(html)
        rango = f"desde {desde:%d-%m-%Y} hasta {hasta:%d-%m-%Y}"
        for fila in arbol.xpath('//table[@id="tableExport"]//tbody/tr'):
            celdas = [" ".join(td.text_content().split()).lower() for td in fila.xpath("./td")]
            if len(celdas) < 4 or celdas[2] != rango or not celdas[3].startswith("recibido"):
                continue
            enlaces = [a.get("href") for a in fila.xpath(".//a[@href]") if a.get("href") not in ("#", "")]
            if enlaces:
                return urljoin(BASE, enlaces[0])
        return None

    def listar_recibidos(self, desde, hasta):
        from ..importador import OBLIGATORIAS, leer_listado_dian

        self._entrar()
        pagina = self._pedir("GET", f"{BASE}/Document/Export")
        datos = self._formulario_exportar(pagina.text)
        datos.update({
            "GroupCode": "2",  # Recibidos
            "ReceiverCode": "",
            "StartDate": f"{desde.month}/{desde.day}/{desde.year} 12:00:00 AM",
            "EndDate": f"{hasta.month}/{hasta.day}/{hasta.year} 11:59:59 PM",
            "export-range": f"{desde:%Y-%m-%d} - {hasta:%Y-%m-%d}",
        })
        self._pedir("POST", f"{BASE}/Document/Export", data=datos, headers={"Referer": f"{BASE}/Document/Export"})
        enlace = None
        for intento in range(self.INTENTOS):
            enlace = self._enlace_listado(self._pedir("GET", f"{BASE}/Document/Export").text, desde, hasta)
            if enlace:
                break
            time.sleep(self.ESPERA_SEG)
        if not enlace:
            raise ErrorDIAN("La DIAN no terminó de generar el listado. Intente en unos minutos.")
        archivo = self._pedir("GET", enlace)
        if not archivo.content.startswith(b"PK"):
            raise ErrorDIAN("La DIAN no entregó el Excel del listado.")
        filas, faltan = leer_listado_dian(archivo.content)
        obligatorias = [c for c in faltan if c in OBLIGATORIAS]
        if obligatorias:
            raise ErrorDIAN("El listado de la DIAN cambió de formato; faltan las columnas: " + ", ".join(obligatorias) + ".")
        return [DocumentoRecibido.desde_fila(f) for f in filas]

    def descargar_xml(self, cufe):
        raise XmlNoDisponible("El XML se sube en ZIP: la descarga por factura en el portal tiene verificación humana.")


def crear_cliente(token: str, nit_receptor: str) -> ClienteDIAN:
    clase = import_string(getattr(settings, "DIAN_CLIENTE", "documentos.dian.cliente.ClienteDIANPortal"))
    return clase(token, nit_receptor)
