"""
Firma XAdES-EPES de los documentos (Anexo técnico 1.9, numeral 10) con el certificado .p12 de la empresa.

- Algoritmo RSA-SHA256, resumen SHA-256, canonicalización C14N 2001.
- Política de firma de la DIAN v2 (URL y resumen en settings para corregirlos sin tocar código).
- Rol del firmante «supplier» (el propio facturador firma: modo software propio/adquirido).
"""
from dataclasses import dataclass
from datetime import datetime

from cryptography import x509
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


def _leer_certificados(datos: bytes):
    """Certificado(s) en PEM, DER o PKCS#7 (.p7b): la entidad a veces entrega el del titular con su cadena."""
    from cryptography.hazmat.primitives.serialization import pkcs7

    if b"-----BEGIN PKCS7-----" in datos:
        return pkcs7.load_pem_pkcs7_certificates(datos)
    if b"-----BEGIN CERTIFICATE-----" in datos:
        return x509.load_pem_x509_certificates(datos)
    try:
        return [x509.load_der_x509_certificate(datos)]
    except ValueError:
        try:
            return pkcs7.load_der_pkcs7_certificates(datos)
        except ValueError:
            raise ErrorCertificado("No se pudo leer el certificado: debe ser el archivo .cer, .crt, .pem o .p7b que entregó la entidad.")


def armar_p12(llave: bytes, certificado: bytes, clave_llave: str = ""):
    """Une la llave privada (generada con la CSR) y el certificado que emite la entidad en un .p12.
    Devuelve (bytes del .p12, clave nueva). Verifica que la llave corresponda al certificado."""
    import secrets

    try:
        privada = serialization.load_pem_private_key(llave, clave_llave.encode() if clave_llave else None)
    except (ValueError, TypeError):
        try:
            privada = serialization.load_der_private_key(llave, clave_llave.encode() if clave_llave else None)
        except (ValueError, TypeError):
            raise ErrorCertificado("No se pudo abrir la llave privada: revise el archivo .key y, si tiene, su clave.")
    certs = _leer_certificados(certificado)
    publica = privada.public_key().public_numbers()
    titular = next((c for c in certs if c.public_key().public_numbers() == publica), None)
    if titular is None:
        raise ErrorCertificado("La llave privada no corresponde a este certificado. Use la llave que se generó con la CSR "
                               "de esta solicitud (no la de una solicitud anterior).")
    cadena = [c for c in certs if c is not titular]
    clave = secrets.token_urlsafe(24)
    p12 = pkcs12.serialize_key_and_certificates(b"kaizen-fe", privada, titular, cadena or None,
                                                serialization.BestAvailableEncryption(clave.encode()))
    return p12, clave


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
