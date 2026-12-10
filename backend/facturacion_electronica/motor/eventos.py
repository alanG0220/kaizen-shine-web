"""
Eventos RADIAN del receptor de una factura electrónica (ApplicationResponse UBL 2.1, anexo técnico 1.9 / Res. 85 de 2022).

030 acuse de recibo · 032 recibo del bien o prestación del servicio (con la persona que recibe) · 033 aceptación expresa ·
031 reclamo (con el concepto). El evento lo genera la empresa que RECIBIÓ la factura (SenderParty) y va dirigido al
emisor de la factura (ReceiverParty). Se firma con el certificado de la empresa y se envía con SendEventUpdateStatus.
"""
from dataclasses import dataclass

from lxml import etree

from . import codigos as C
from .ubl import DIAN, NIT_DIAN, NS, Parte, TRIBUTOS, _e

RAIZ = "urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2"
PERFIL = "DIAN 2.1: ApplicationResponse de la Factura Electrónica de Venta"
DESCRIPCIONES = {
    "030": "Acuse de recibo de Factura Electrónica de Venta",
    "031": "Documento validado por la DIAN",  # se reemplaza por el texto del concepto de reclamo
    "032": "Recibo del bien y/o prestación del servicio",
    "033": "Aceptación expresa",
}
CONCEPTOS_RECLAMO = {"01": "Documento con inconsistencias", "02": "Mercancía no entregada totalmente",
                     "03": "Mercancía no entregada parcialmente", "04": "Servicio no prestado"}


@dataclass
class Evento:
    numero: str  # Num_DE: consecutivo propio del evento
    codigo: str  # 030, 031, 032, 033
    fecha: str  # AAAA-MM-DD
    hora: str  # HH:MM:SS-05:00
    genera: Parte  # la empresa que recibió la factura
    recibe: Parte  # el emisor de la factura (proveedor)
    factura_id: str  # prefijo + número de la factura
    cufe: str
    tipo_documento: str = "01"  # 01 factura electrónica de venta
    concepto_reclamo: str = ""
    persona: dict | None = None  # 032: {"documento", "tipo", "nombres", "apellidos", "cargo", "area"}


def _parte_tributaria(padre, etiqueta, p: Parte):
    tax = _e(_e(padre, etiqueta), "cac:PartyTaxScheme")
    _e(tax, "cbc:RegistrationName", p.nombre)
    attrs = {**DIAN, "schemeName": p.tipo_documento}
    if p.tipo_documento == "31":
        attrs["schemeID"] = p.dv
    _e(tax, "cbc:CompanyID", p.documento, **attrs)
    _e(tax, "cbc:TaxLevelCode", p.responsabilidades, listName="48")
    esquema = _e(tax, "cac:TaxScheme")
    _e(esquema, "cbc:ID", p.tributo)
    _e(esquema, "cbc:Name", TRIBUTOS[p.tributo])


def armar(ev: Evento, software_id, pin, ambiente, nit_software=None):
    """Devuelve (árbol XML sin firmar, CUDE del evento)."""
    if ev.codigo not in DESCRIPCIONES:
        raise ValueError(f"Evento {ev.codigo} no soportado.")
    if ev.codigo == "031" and ev.concepto_reclamo not in CONCEPTOS_RECLAMO:
        raise ValueError("El reclamo requiere el concepto (01 a 04).")
    if ev.codigo == "032" and not (ev.persona and ev.persona.get("documento") and ev.persona.get("nombres")):
        raise ValueError("El recibo del bien o servicio requiere el nombre y el documento de quien recibe.")
    cude = C.cude_evento(ev.numero, ev.fecha, ev.hora, ev.genera.documento, ev.recibe.documento, ev.codigo,
                         ev.factura_id, ev.tipo_documento, pin)
    nsmap = {**NS, None: RAIZ}
    raiz = etree.Element(f"{{{RAIZ}}}ApplicationResponse", nsmap=nsmap)

    ext = _e(raiz, "ext:UBLExtensions")
    dian = _e(_e(_e(ext, "ext:UBLExtension"), "ext:ExtensionContent"), "sts:DianExtensions")
    _e(_e(dian, "sts:InvoiceSource"), "cbc:IdentificationCode", "CO", listAgencyID="6",
       listAgencyName="United Nations Economic Commission for Europe",
       listSchemeURI="urn:oasis:names:specification:ubl:codelist:gc:CountryIdentificationCode-2.1")
    proveedor = _e(dian, "sts:SoftwareProvider")
    _e(proveedor, "sts:ProviderID", nit_software or ev.genera.documento, **DIAN, schemeID=ev.genera.dv, schemeName="31")
    _e(proveedor, "sts:SoftwareID", software_id, **DIAN)
    _e(dian, "sts:SoftwareSecurityCode", C.codigo_seguridad_software(software_id, pin, ev.numero), **DIAN)
    _e(_e(dian, "sts:AuthorizationProvider"), "sts:AuthorizationProviderID", NIT_DIAN, **DIAN, schemeID="4", schemeName="31")
    _e(dian, "sts:QRCode", f"{C.URL_QR[ambiente]}{cude}")
    _e(_e(_e(ext, "ext:UBLExtension"), "ext:ExtensionContent"), "ds:Signature", Id="placeholder")

    _e(raiz, "cbc:UBLVersionID", "UBL 2.1")
    _e(raiz, "cbc:CustomizationID", "1")
    _e(raiz, "cbc:ProfileID", PERFIL)
    _e(raiz, "cbc:ProfileExecutionID", ambiente)
    _e(raiz, "cbc:ID", ev.numero)
    _e(raiz, "cbc:UUID", cude, schemeID=ambiente, schemeName="CUDE-SHA384")
    _e(raiz, "cbc:IssueDate", ev.fecha)
    _e(raiz, "cbc:IssueTime", ev.hora)
    _parte_tributaria(raiz, "cac:SenderParty", ev.genera)
    _parte_tributaria(raiz, "cac:ReceiverParty", ev.recibe)

    resp = _e(raiz, "cac:DocumentResponse")
    r = _e(resp, "cac:Response")
    if ev.codigo == "031":
        _e(r, "cbc:ResponseCode", ev.codigo, listID=ev.concepto_reclamo)
        _e(r, "cbc:Description", CONCEPTOS_RECLAMO[ev.concepto_reclamo])
    else:
        _e(r, "cbc:ResponseCode", ev.codigo)
        _e(r, "cbc:Description", DESCRIPCIONES[ev.codigo])
    ref = _e(resp, "cac:DocumentReference")
    _e(ref, "cbc:ID", ev.factura_id)
    _e(ref, "cbc:UUID", ev.cufe, schemeName="CUFE-SHA384")
    _e(ref, "cbc:DocumentTypeCode", ev.tipo_documento)
    if ev.codigo == "032":
        p = ev.persona
        persona = _e(_e(resp, "cac:IssuerParty"), "cac:Person")
        _e(persona, "cbc:ID", p["documento"], schemeName=p.get("tipo") or "13")
        _e(persona, "cbc:FirstName", p["nombres"])
        _e(persona, "cbc:FamilyName", p.get("apellidos") or "-")
        _e(persona, "cbc:JobTitle", p.get("cargo") or "Recepción")
        _e(persona, "cbc:OrganizationDepartment", p.get("area") or "Compras")
    return raiz, cude


def persona_desde_texto(texto):
    """«Ana María Pérez 52123456» → nombres, apellidos y documento (el documento es el último número)."""
    partes = (texto or "").replace(",", " ").split()
    documento = next((x for x in reversed(partes) if x.replace(".", "").isdigit()), "")
    nombres = [x for x in partes if x != documento and not x.upper().startswith(("CC", "C.C"))]
    if not documento or not nombres:
        return None
    mitad = max(1, len(nombres) // 2)
    return {"documento": documento.replace(".", ""), "tipo": "13", "nombres": " ".join(nombres[:mitad]),
            "apellidos": " ".join(nombres[mitad:]) or "-"}
