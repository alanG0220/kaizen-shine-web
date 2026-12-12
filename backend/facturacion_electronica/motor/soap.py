"""
Servicio web de la DIAN (SOAP 1.2 con WS-Security y WS-Addressing).

El mensaje se firma con el mismo certificado de la empresa: Timestamp + BinarySecurityToken y una
firma RSA-SHA256 sobre <wsa:To> con canonicalización exclusiva, como lo exige WcfDianCustomerServices.
"""
import base64
import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

URL = {"1": "https://vpfe.dian.gov.co/WcfDianCustomerServices.svc",
       "2": "https://vpfe-hab.dian.gov.co/WcfDianCustomerServices.svc"}
ACCION = "http://wcf.dian.colombia/IWcfDianCustomerServices/"
SOAP = "http://www.w3.org/2003/05/soap-envelope"
WCF = "http://wcf.dian.colombia"
WSA = "http://www.w3.org/2005/08/addressing"
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
DS = "http://www.w3.org/2000/09/xmldsig#"
EC = "http://www.w3.org/2001/10/xml-exc-c14n#"
X509 = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-x509-token-profile-1.0#X509v3"
B64 = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary"


class ErrorDIAN(Exception):
    pass


@dataclass
class Respuesta:
    valido: bool = False
    codigo: str = ""
    descripcion: str = ""
    mensaje: str = ""
    errores: list = field(default_factory=list)
    clave: str = ""  # XmlDocumentKey (CUFE) o ZipKey (trackId del set de pruebas)
    application_response: bytes = b""
    crudo: str = ""


def _q(ns, nombre):
    return f"{{{ns}}}{nombre}"


def _sub(padre, ns, nombre, texto=None, **attrs):
    el = etree.SubElement(padre, _q(ns, nombre))
    for k, v in attrs.items():
        el.set(k, v)
    if texto is not None:
        el.text = texto
    return el


def sobre(metodo, parametros, certificado, ambiente, ahora=None):
    """Arma y firma el sobre SOAP para el método (SendTestSetAsync, SendBillSync, GetStatusZip, GetStatus…)."""
    ahora = ahora or datetime.now(timezone.utc)
    sid = uuid.uuid4().hex.upper()
    env = etree.Element(_q(SOAP, "Envelope"), nsmap={"soap": SOAP, "wcf": WCF})
    cab = _sub(env, SOAP, "Header")
    seg = etree.SubElement(cab, _q(WSSE, "Security"), nsmap={"wsse": WSSE, "wsu": WSU})
    ts = _sub(seg, WSU, "Timestamp", **{_q(WSU, "Id"): f"TS-{sid}"})
    _sub(ts, WSU, "Created", ahora.strftime("%Y-%m-%dT%H:%M:%S.000Z"))
    _sub(ts, WSU, "Expires", (ahora + timedelta(seconds=60000)).strftime("%Y-%m-%dT%H:%M:%S.000Z"))
    der = certificado.cert.public_bytes(serialization.Encoding.DER)
    _sub(seg, WSSE, "BinarySecurityToken", base64.b64encode(der).decode(),
         EncodingType=B64, ValueType=X509, **{_q(WSU, "Id"): f"X509-{sid}"})
    accion = etree.SubElement(cab, _q(WSA, "Action"), nsmap={"wsa": WSA})
    accion.text = ACCION + metodo
    to = etree.SubElement(cab, _q(WSA, "To"), nsmap={"wsa": WSA, "wsu": WSU})
    to.set(_q(WSU, "Id"), f"ID-{sid}")
    to.text = URL[ambiente]
    cuerpo = _sub(_sub(env, SOAP, "Body"), WCF, metodo)
    for nombre, valor in parametros:
        _sub(cuerpo, WCF, nombre, valor)

    # Firma de <wsa:To>. Se arma el esqueleto, se reparsea (para que la canonicalización exclusiva vea los
    # espacios de nombres heredados igual que la DIAN) y luego se calculan el resumen y la firma.
    firma = etree.SubElement(seg, _q(DS, "Signature"), nsmap={"ds": DS}, Id=f"SIG-{sid}")
    info = _sub(firma, DS, "SignedInfo")
    canon = _sub(info, DS, "CanonicalizationMethod", Algorithm=EC)
    etree.SubElement(canon, _q(EC, "InclusiveNamespaces"), nsmap={"ec": EC}, PrefixList="wsa soap wcf")
    _sub(info, DS, "SignatureMethod", Algorithm="http://www.w3.org/2001/04/xmldsig-more#rsa-sha256")
    ref = _sub(info, DS, "Reference", URI=f"#ID-{sid}")
    tr = _sub(_sub(ref, DS, "Transforms"), DS, "Transform", Algorithm=EC)
    etree.SubElement(tr, _q(EC, "InclusiveNamespaces"), nsmap={"ec": EC}, PrefixList="soap wcf")
    _sub(ref, DS, "DigestMethod", Algorithm="http://www.w3.org/2001/04/xmlenc#sha256")
    _sub(ref, DS, "DigestValue", "")
    _sub(firma, DS, "SignatureValue", "")
    str_ = _sub(_sub(firma, DS, "KeyInfo", Id=f"KI-{sid}"), WSSE, "SecurityTokenReference", **{_q(WSU, "Id"): f"STR-{sid}"})
    _sub(str_, WSSE, "Reference", URI=f"#X509-{sid}", ValueType=X509)

    env = etree.fromstring(etree.tostring(env))
    nsx = {"wsa": WSA, "ds": DS}
    to = env.xpath("//wsa:To", namespaces=nsx)[0]
    to_c14n = etree.tostring(to, method="c14n", exclusive=True, inclusive_ns_prefixes=["soap", "wcf"])
    env.xpath("//ds:DigestValue", namespaces=nsx)[0].text = base64.b64encode(hashlib.sha256(to_c14n).digest()).decode()
    info = env.xpath("//ds:SignedInfo", namespaces=nsx)[0]
    info_c14n = etree.tostring(info, method="c14n", exclusive=True, inclusive_ns_prefixes=["wsa", "soap", "wcf"])
    valor = certificado.clave.sign(info_c14n, padding.PKCS1v15(), hashes.SHA256())
    env.xpath("//ds:SignatureValue", namespaces=nsx)[0].text = base64.b64encode(valor).decode()
    return etree.tostring(env, encoding="utf-8")


def _texto(raiz, nombre):
    el = raiz.find(f".//{{*}}{nombre}")
    return el.text.strip() if el is not None and el.text else ""


def interpretar(contenido: bytes) -> Respuesta:
    try:
        raiz = etree.fromstring(contenido)
    except etree.XMLSyntaxError:
        raise ErrorDIAN(f"Respuesta no válida de la DIAN: {contenido[:200]!r}")
    falla = raiz.find(".//{*}Fault")
    if falla is not None:
        raise ErrorDIAN("La DIAN rechazó el mensaje: " + " ".join(t.strip() for t in falla.itertext() if t.strip())[:500])
    errores = [e.text.strip() for e in raiz.findall(".//{*}ErrorMessage/{*}string") if e.text]
    errores += [e.text.strip() for e in raiz.findall(".//{*}ErrorMessageList//{*}processedMessage") if e.text]
    xml_b64 = _texto(raiz, "XmlBase64Bytes")
    return Respuesta(valido=_texto(raiz, "IsValid").lower() == "true", codigo=_texto(raiz, "StatusCode"),
                     descripcion=_texto(raiz, "StatusDescription"), mensaje=_texto(raiz, "StatusMessage"),
                     errores=errores, clave=_texto(raiz, "XmlDocumentKey") or _texto(raiz, "ZipKey"),
                     application_response=base64.b64decode(xml_b64) if xml_b64 else b"",
                     crudo=contenido.decode("utf-8", "replace")[:5000])


def llamar(metodo, parametros, certificado, ambiente, timeout=60):
    cuerpo = sobre(metodo, parametros, certificado, ambiente)
    try:
        r = requests.post(URL[ambiente], data=cuerpo, timeout=timeout,
                          headers={"Content-Type": f'application/soap+xml; charset=utf-8; action="{ACCION}{metodo}"'})
    except requests.RequestException as e:
        raise ErrorDIAN(f"No hubo conexión con la DIAN: {e}")
    return interpretar(r.content)


def enviar_set_pruebas(nombre_zip, zip_bytes, test_set_id, certificado):
    return llamar("SendTestSetAsync", [("fileName", nombre_zip), ("contentFile", base64.b64encode(zip_bytes).decode()),
                                       ("testSetId", test_set_id)], certificado, "2")


def enviar_documento(nombre_zip, zip_bytes, certificado, ambiente):
    return llamar("SendBillSync", [("fileName", nombre_zip), ("contentFile", base64.b64encode(zip_bytes).decode())],
                  certificado, ambiente)


def estado_zip(track_id, certificado, ambiente):
    return llamar("GetStatusZip", [("trackId", track_id)], certificado, ambiente)


def estado(track_id, certificado, ambiente):
    return llamar("GetStatus", [("trackId", track_id)], certificado, ambiente)


def enviar_evento(nombre_zip, zip_bytes, certificado, ambiente):
    return llamar("SendEventUpdateStatus", [("contentFile", base64.b64encode(zip_bytes).decode())], certificado, ambiente)


# --------------------------------------------------------------------------- consultas con el certificado
# Anexo técnico 1.9 (Res. 165 de 2023), 7.14: «el usuario autenticado con certificado digital corresponda al NIT de la
# empresa emisora o receptora del UBL consultado». Sirve para lo emitido y para lo recibido, sin portal ni captcha.
def descargar_xml(cufe, certificado, ambiente="1", timeout=60):
    """XML (UBL) de un documento electrónico por su CUFE/CUDE (GetXmlByDocumentKey)."""
    cuerpo = sobre("GetXmlByDocumentKey", [("trackId", cufe)], certificado, ambiente)
    try:
        r = requests.post(URL[ambiente], data=cuerpo, timeout=timeout,
                          headers={"Content-Type": f'application/soap+xml; charset=utf-8; action="{ACCION}GetXmlByDocumentKey"'})
    except requests.RequestException as e:
        raise ErrorDIAN(f"No hubo conexión con la DIAN: {e}")
    try:
        raiz = etree.fromstring(r.content)
    except etree.XMLSyntaxError:
        raise ErrorDIAN(f"Respuesta no válida de la DIAN (HTTP {r.status_code}).")
    falla = raiz.find(".//{*}Fault")
    if falla is not None:
        raise ErrorDIAN("La DIAN rechazó la consulta: " + " ".join(t.strip() for t in falla.itertext() if t.strip())[:300])
    contenido = _texto(raiz, "XmlBytesBase64")
    if not contenido:
        codigo, mensaje = _texto(raiz, "Code"), _texto(raiz, "Message")
        raise ErrorDIAN(f"La DIAN no entregó el XML ({codigo} {mensaje})".strip())
    return base64.b64decode(contenido)


EVENTOS = {"030": "Acuse de recibo", "031": "Reclamo", "032": "Recibo del bien o servicio", "033": "Aceptación expresa",
           "034": "Aceptación tácita", "035": "Aval", "036": "Inscripción como título valor", "037": "Endoso en propiedad",
           "038": "Endoso en garantía", "039": "Endoso en procuración", "040": "Cancelación de endoso",
           "041": "Limitación de circulación", "042": "Terminación de limitación", "043": "Mandato",
           "044": "Terminación de mandato", "045": "Pago", "046": "Informe para el pago", "047": "Endoso con efectos de cesión"}


def eventos_factura(cufe, certificado, ambiente="1"):
    """Eventos registrados de una factura (GetStatusEvent): [{"codigo", "nombre", "fecha", "emisor"}]."""
    r = llamar("GetStatusEvent", [("trackId", cufe)], certificado, ambiente)
    if not r.application_response:
        return []
    try:
        raiz = etree.fromstring(r.application_response)
    except etree.XMLSyntaxError:
        return []
    salida = []
    for resp in raiz.iter("{*}DocumentResponse"):
        codigo = _texto(resp, "ResponseCode")
        if not codigo:
            continue
        salida.append({"codigo": codigo, "nombre": EVENTOS.get(codigo, codigo),
                       "fecha": _texto(resp, "EffectiveDate") or _texto(raiz, "IssueDate"),
                       "emisor": _texto(resp, "IssuerParty") or ""})
    return salida


def rangos_numeracion(nit, software_id, certificado, ambiente="1", nit_proveedor=None):
    """
    Rangos de numeración autorizados al NIT para el software (GetNumberingRange): resolución, fecha, prefijo, rango,
    vigencia y clave técnica. accountCodeT es el NIT de quien opera el software: la misma empresa en «software propio».
    """
    cuerpo = sobre("GetNumberingRange", [("accountCode", nit), ("accountCodeT", nit_proveedor or nit),
                                         ("softwareCode", software_id)], certificado, ambiente)
    try:
        r = requests.post(URL[ambiente], data=cuerpo, timeout=60,
                          headers={"Content-Type": f'application/soap+xml; charset=utf-8; action="{ACCION}GetNumberingRange"'})
    except requests.RequestException as e:
        raise ErrorDIAN(f"No hubo conexión con la DIAN: {e}")
    return interpretar_rangos(r.content)


def interpretar_rangos(contenido: bytes):
    try:
        raiz = etree.fromstring(contenido)
    except etree.XMLSyntaxError:
        raise ErrorDIAN("Respuesta no válida de la DIAN a la consulta de rangos.")
    falla = raiz.find(".//{*}Fault")
    if falla is not None:
        raise ErrorDIAN("La DIAN rechazó la consulta: " + " ".join(t.strip() for t in falla.itertext() if t.strip())[:300])
    rangos = []
    for nodo in raiz.iter("{*}NumberRangeResponse"):
        def t(nombre):
            el = nodo.find(f"{{*}}{nombre}")
            return el.text.strip() if el is not None and el.text else ""

        if not t("ResolutionNumber"):
            continue
        rangos.append({"numero_resolucion": t("ResolutionNumber"), "fecha_resolucion": t("ResolutionDate")[:10],
                       "prefijo": t("Prefix"), "desde": int(t("FromNumber") or 0), "hasta": int(t("ToNumber") or 0),
                       "vigencia_desde": t("ValidDateFrom")[:10], "vigencia_hasta": t("ValidDateTo")[:10],
                       "clave_tecnica": t("TechnicalKey")})
    if not rangos:
        codigo, mensaje = _texto(raiz, "OperationCode"), _texto(raiz, "OperationDescription")
        if codigo and codigo != "100":
            raise ErrorDIAN(f"La DIAN respondió {codigo}: {mensaje or 'sin rangos para este software'}.")
    return rangos
