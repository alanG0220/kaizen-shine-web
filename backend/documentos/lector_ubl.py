"""
Lector de factura electrónica DIAN (UBL 2.1).

Acepta:
- AttachedDocument (lo más común en el correo): el Invoice viene dentro de
  cac:Attachment/cac:ExternalReference/cbc:Description como CDATA.
- Invoice, CreditNote o DebitNote directos.

Devuelve un dict plano con encabezado, proveedor, líneas e impuestos.
Las rutas siguen el Anexo Técnico; hay que validarlas con XML reales de varios
proveedores tecnológicos, porque cada uno las llena distinto.
"""
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation

from lxml import etree

NS = {
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
}
# Códigos de tributo DIAN
IVA, INC, RETEFUENTE, RETEIVA, RETEICA = "01", "04", "06", "05", "07"

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=True, huge_tree=False)


class ErrorLector(ValueError):
    pass


@dataclass
class Linea:
    orden: int
    descripcion: str
    cantidad: Decimal
    base: Decimal
    iva: Decimal = Decimal(0)
    tarifa_iva: Decimal = Decimal(0)
    inc: Decimal = Decimal(0)


@dataclass
class FacturaLeida:
    tipo: str  # FC, NC, ND
    cufe: str
    prefijo: str
    numero: str
    fecha: str
    proveedor_nit: str
    proveedor_dv: str
    proveedor_nombre: str
    proveedor_responsabilidades: str
    proveedor_municipio: str
    proveedor_ciiu: str
    proveedor_tipo_persona: str  # "1" jurídica, "2" natural (cbc:AdditionalAccountID)
    receptor_nit: str
    subtotal: Decimal
    iva: Decimal
    inc: Decimal
    retenciones_informadas: Decimal
    total: Decimal
    forma_pago: str = ""  # "1" contado, "2" crédito (cac:PaymentMeans/cbc:ID)
    vencimiento: str = ""
    lineas: list = field(default_factory=list)
    avisos: list = field(default_factory=list)

    def como_dict(self):
        return asdict(self)
    proveedor_direccion: str = ""
    proveedor_correo: str = ""
    proveedor_telefono: str = ""


def _dec(valor):
    try:
        return Decimal(str(valor).strip()) if valor not in (None, "") else Decimal(0)
    except InvalidOperation:
        return Decimal(0)


def _txt(nodo, ruta):
    r = nodo.xpath(ruta, namespaces=NS)
    if not r:
        return ""
    v = r[0]
    return (v if isinstance(v, str) else (v.text or "")).strip()


def _raiz_documento(contenido: bytes):
    """Devuelve el nodo Invoice/CreditNote/DebitNote, sacándolo del AttachedDocument si hace falta."""
    try:
        raiz = etree.fromstring(contenido, _PARSER)
    except etree.XMLSyntaxError as e:
        raise ErrorLector(f"XML mal formado: {e}") from e
    nombre = etree.QName(raiz).localname
    if nombre in ("Invoice", "CreditNote", "DebitNote"):
        return raiz
    if nombre == "AttachedDocument":
        for desc in raiz.xpath(
            "cac:Attachment/cac:ExternalReference/cbc:Description", namespaces=NS
        ):
            texto = (desc.text or "").strip()
            if texto.startswith("<?xml") or texto.startswith("<"):
                return _raiz_documento(texto.encode("utf-8"))
        raise ErrorLector("AttachedDocument sin factura embebida")
    raise ErrorLector(f"Tipo de XML no reconocido: {nombre}")


def _impuestos(nodo, ruta_total="cac:TaxTotal"):
    """Suma por código de tributo los TaxSubtotal de un nodo."""
    suma = {}
    for st in nodo.xpath(f"{ruta_total}/cac:TaxSubtotal", namespaces=NS):
        cod = _txt(st, "cac:TaxCategory/cac:TaxScheme/cbc:ID")
        suma[cod] = suma.get(cod, Decimal(0)) + _dec(_txt(st, "cbc:TaxAmount"))
    return suma


def leer(contenido: bytes) -> FacturaLeida:
    doc = _raiz_documento(contenido)
    nombre = etree.QName(doc).localname
    tipo = {"Invoice": "FC", "CreditNote": "NC", "DebitNote": "ND"}[nombre]
    avisos = []

    numero_completo = _txt(doc, "cbc:ID")
    # El prefijo no siempre viene aparte; se separa de cbc:ID (letras iniciales).
    i = 0
    while i < len(numero_completo) and not numero_completo[i].isdigit():
        i += 1
    prefijo, numero = numero_completo[:i], numero_completo[i:]

    prov = doc.xpath("cac:AccountingSupplierParty/cac:Party", namespaces=NS)
    if not prov:
        raise ErrorLector("No se encontró el proveedor (AccountingSupplierParty)")
    prov = prov[0]
    nit_nodo = prov.xpath("cac:PartyTaxScheme/cbc:CompanyID", namespaces=NS)
    proveedor_nit = (nit_nodo[0].text or "").strip() if nit_nodo else ""
    proveedor_dv = nit_nodo[0].get("schemeID", "") if nit_nodo else ""
    proveedor_nombre = _txt(prov, "cac:PartyTaxScheme/cbc:RegistrationName") or _txt(
        prov, "cac:PartyName/cbc:Name"
    )
    responsabilidades = _txt(prov, "cac:PartyTaxScheme/cbc:TaxLevelCode")
    municipio = _txt(prov, "cac:PhysicalLocation/cac:Address/cbc:ID") or _txt(
        prov, "cac:PartyTaxScheme/cac:RegistrationAddress/cbc:ID"
    )
    direccion = (_txt(prov, "cac:PhysicalLocation/cac:Address/cac:AddressLine/cbc:Line")
                 or _txt(prov, "cac:PartyTaxScheme/cac:RegistrationAddress/cac:AddressLine/cbc:Line"))
    correo = _txt(prov, "cac:Contact/cbc:ElectronicMail")
    telefono = _txt(prov, "cac:Contact/cbc:Telephone")
    asp = doc.xpath("cac:AccountingSupplierParty", namespaces=NS)[0]
    tipo_persona = _txt(asp, "cbc:AdditionalAccountID")
    # El CIIU puede venir en la parte o en el esquema tributario, separado por ";" si son varios
    ciiu = (_txt(prov, "cbc:IndustryClassificationCode") or _txt(prov, "cac:PartyTaxScheme/cbc:IndustryClassificationCode")).split(";")[0].strip()
    if not proveedor_nit:
        avisos.append("Sin NIT del proveedor")
    if not ciiu:
        avisos.append("El XML no trae el CIIU del proveedor (completar desde el RUT)")
    if not responsabilidades:
        avisos.append("Sin responsabilidades fiscales del proveedor (revisar RUT)")

    receptor_nit = _txt(doc, "cac:AccountingCustomerParty/cac:Party/cac:PartyTaxScheme/cbc:CompanyID")

    imp = _impuestos(doc)
    ret = _impuestos(doc, "cac:WithholdingTaxTotal")
    ruta_lineas = {"FC": "cac:InvoiceLine", "NC": "cac:CreditNoteLine", "ND": "cac:DebitNoteLine"}[tipo]
    ruta_cant = {"FC": "cbc:InvoicedQuantity", "NC": "cbc:CreditedQuantity", "ND": "cbc:DebitedQuantity"}[tipo]
    lineas = []
    for n, ln in enumerate(doc.xpath(ruta_lineas, namespaces=NS), start=1):
        li = _impuestos(ln)
        tarifa = _txt(ln, "cac:TaxTotal/cac:TaxSubtotal[cac:TaxCategory/cac:TaxScheme/cbc:ID='01']/cac:TaxCategory/cbc:Percent")
        lineas.append(
            Linea(
                orden=n,
                descripcion=_txt(ln, "cac:Item/cbc:Description")[:500],
                cantidad=_dec(_txt(ln, ruta_cant)),
                base=_dec(_txt(ln, "cbc:LineExtensionAmount")),
                iva=li.get(IVA, Decimal(0)),
                tarifa_iva=_dec(tarifa),
                inc=li.get(INC, Decimal(0)),
            )
        )
    tot = "cac:LegalMonetaryTotal" if tipo != "ND" else "cac:RequestedMonetaryTotal"
    subtotal = _dec(_txt(doc, f"{tot}/cbc:LineExtensionAmount"))
    total = _dec(_txt(doc, f"{tot}/cbc:PayableAmount"))

    if lineas and abs(sum(l.base for l in lineas) - subtotal) > 1:
        avisos.append("La suma de las líneas no coincide con el subtotal")

    return FacturaLeida(
        tipo=tipo,
        cufe=_txt(doc, "cbc:UUID"),
        prefijo=prefijo,
        numero=numero,
        fecha=_txt(doc, "cbc:IssueDate"),
        proveedor_nit=proveedor_nit,
        proveedor_dv=proveedor_dv,
        proveedor_nombre=proveedor_nombre,
        proveedor_responsabilidades=responsabilidades,
        proveedor_municipio=municipio,
        proveedor_ciiu=ciiu,
        proveedor_tipo_persona=tipo_persona,
        proveedor_direccion=" ".join(direccion.split())[:200], proveedor_correo=correo.strip()[:254],
        proveedor_telefono=telefono.strip()[:50],
        receptor_nit=receptor_nit,
        subtotal=subtotal,
        iva=imp.get(IVA, Decimal(0)),
        inc=imp.get(INC, Decimal(0)),
        retenciones_informadas=sum(ret.values(), Decimal(0)),
        total=total,
        forma_pago=_txt(doc, "cac:PaymentMeans/cbc:ID"),
        vencimiento=_txt(doc, "cac:PaymentMeans/cbc:PaymentDueDate") or _txt(doc, "cbc:DueDate"),
        lineas=lineas,
        avisos=avisos,
    )
