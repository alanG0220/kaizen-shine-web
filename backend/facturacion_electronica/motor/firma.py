"""
Firma XAdES-EPES de los documentos (Anexo técnico 1.9, numeral 10) con el certificado .p12 de la empresa.

- Algoritmo RSA-SHA256, resumen SHA-256, canonicalización C14N 2001.
- Política de firma de la DIAN v2 (URL y resumen en settings para corregirlos sin tocar código).
- Rol del firmante «supplier» (el propio facturador firma: modo software propio/adquirido).
"""
from dataclasses import dataclass
from datetime import datetime

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from django.conf import settings
from lxml import etree
from signxml import DigestAlgorithm, SignatureMethod
from signxml.xades import XAdESSignaturePolicy, XAdESSigner

POLITICA_URL = "https://facturaelectronica.dian.gov.co/politicadefirma/v2/politicadefirmav2.pdf"
POLITICA_DESCRIPCION = "Política de firma para facturas electrónicas de la República de Colombia"
# Resumen SHA-256 (base64) del PDF de la política v2. Se confirma en el set de pruebas; si la DIAN
# responde que no coincide, se ajusta DIAN_POLITICA_FIRMA_SHA256 en el panel sin desplegar código.
POLITICA_SHA256 = "dMoMvtcG5aIzgYo0tIsSQeVJBDnUnfSOfBpxXrmor0Y="
C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"


class ErrorCertificado(Exception):
    pass


@dataclass
class Certificado:
    clave: object
    cert: object
    cadena: list

    @property
    def titular(self):
        return self.cert.subject.rfc4514_string()

    @property
    def vence(self):
        return self.cert.not_valid_after_utc.date()

    def pem(self):
        return [c.public_bytes(serialization.Encoding.PEM) for c in [self.cert, *self.cadena]]


def cargar(p12: bytes, clave: str) -> Certificado:
    try:
        llave, cert, extra = pkcs12.load_key_and_certificates(p12, clave.encode() if clave else None)
    except ValueError:
        raise ErrorCertificado("No se pudo abrir el certificado: revise el archivo .p12 y su clave.")
    if llave is None or cert is None:
        raise ErrorCertificado("El archivo no trae la llave privada y el certificado.")
    c = Certificado(llave, cert, list(extra or []))
    if c.vence < datetime.utcnow().date():
        raise ErrorCertificado(f"El certificado venció el {c.vence:%d/%m/%Y}.")
    return c


def firmar(raiz, certificado: Certificado):
    """Firma el documento en el lugar del <ds:Signature Id="placeholder"/> y devuelve el árbol firmado."""
    politica = XAdESSignaturePolicy(
        Identifier=getattr(settings, "DIAN_POLITICA_FIRMA_URL", POLITICA_URL),
        Description=POLITICA_DESCRIPCION,
        DigestMethod=DigestAlgorithm.SHA256,
        DigestValue=getattr(settings, "DIAN_POLITICA_FIRMA_SHA256", POLITICA_SHA256),
    )
    firmante = XAdESSigner(signature_policy=politica, claimed_roles=["supplier"],
                           signature_algorithm=SignatureMethod.RSA_SHA256, digest_algorithm=DigestAlgorithm.SHA256,
                           c14n_algorithm=C14N)
    llave = certificado.clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                            serialization.NoEncryption())
    return firmante.sign(raiz, key=llave, cert=[p.decode() for p in certificado.pem()])


def bytes_xml(raiz):
    return etree.tostring(raiz, xml_declaration=True, encoding="UTF-8", standalone=False)
