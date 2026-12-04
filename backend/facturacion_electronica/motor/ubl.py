"""
XML UBL 2.1 de la factura electrónica de venta (Anexo técnico 1.9).

Se arma a partir de datos neutros (dataclasses) para que la misma función sirva a la factura que nace
en ventas, en el POS o en el set de pruebas de la DIAN.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from lxml import etree

from . import codigos as C

NS = {
    None: "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "ds": "http://www.w3.org/2000/09/xmldsig#",
    "ext": "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2",
    "sts": "dian:gov:co:facturaelectronica:Structures-2-1",
    "xades": "http://uri.etsi.org/01903/v1.3.2#",
    "xades141": "http://uri.etsi.org/01903/v1.4.1#",
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
}
DIAN = {"schemeAgencyID": "195", "schemeAgencyName": "CO, DIAN (Dirección de Impuestos y Aduanas Nacionales)"}
NIT_DIAN = "800197268"
TRIBUTOS = {"01": "IVA", "04": "INC", "03": "ICA", "ZZ": "No aplica"}


@dataclass
class Parte:
    documento: str  # sin DV
    nombre: str
    tipo_documento: str = "31"  # 31 NIT, 13 cédula, 22 extranjería, 41 pasaporte
    dv: str = ""
    persona: str = "1"  # 1 jurídica, 2 natural
    responsabilidades: str = "R-99-PN"  # O-13;O-15;O-23;O-47;R-99-PN
    tributo: str = "01"  # 01 IVA, ZZ no aplica
    municipio: str = "11001"
    ciudad: str = "Bogotá, D.C."
    departamento: str = "Bogotá"
    cod_departamento: str = "11"
    direccion: str = ""
    correo: str = ""
    telefono: str = ""


@dataclass
class Linea:
    descripcion: str
    cantidad: Decimal
    precio: Decimal  # unitario sin impuestos
    codigo: str = ""
    unidad: str = "94"  # 94 unidad
    iva: Decimal = Decimal("0")  # porcentaje
    inc: Decimal = Decimal("0")  # porcentaje

    @property
    def base(self):
        return (self.cantidad * self.precio).quantize(Decimal("0.01"))

    def impuesto(self, pct):
        return (self.base * pct / 100).quantize(Decimal("0.01"))


@dataclass
class Resolucion:
    numero: str
    desde: int
    hasta: int
    vigencia_desde: str
    vigencia_hasta: str
    prefijo: str = ""
    clave_tecnica: str = ""


@dataclass
class Factura:
    emisor: Parte
    adquirente: Parte
    resolucion: Resolucion
    numero: int
    fecha: str  # AAAA-MM-DD
    hora: str  # HH:MM:SS-05:00
    lineas: list = field(default_factory=list)
    forma_pago: str = "1"  # 1 contado, 2 crédito
    medio_pago: str = "10"  # 10 efectivo, 42 consignación, 47 transferencia, 48 tarjeta crédito, 49 débito, ZZZ otro
    vence: str = ""
    nota: str = ""
    tipo_operacion: str = "10"  # 10 estándar
    tipo_factura: str = "01"  # 01 venta, 04 contingencia

    @property
    def id(self):
        return f"{self.resolucion.prefijo}{self.numero}"

    def totales(self):
        base = sum((l.base for l in self.lineas), Decimal("0"))
        impuestos = {}
        for l in self.lineas:
            for codigo, pct in (("01", l.iva), ("04", l.inc)):
                if codigo == "01" or pct:
                    clave = (codigo, pct)
                    b, v = impuestos.get(clave, (Decimal("0"), Decimal("0")))
                    impuestos[clave] = (b + l.base, v + l.impuesto(pct))
        iva = sum((v for (c, _), (_, v) in impuestos.items() if c == "01"), Decimal("0"))
        inc = sum((v for (c, _), (_, v) in impuestos.items() if c == "04"), Decimal("0"))
        return {"base": base, "iva": iva, "inc": inc, "total": base + iva + inc, "impuestos": impuestos}


def _e(padre, etiqueta, texto=None, **attrs):
    pref, nombre = etiqueta.split(":") if ":" in etiqueta else (None, etiqueta)
    el = etree.SubElement(padre, f"{{{NS[pref]}}}{nombre}")
    for k, v in attrs.items():
        el.set(k, v)
    if texto is not None:
        el.text = str(texto)
    return el


def _monto(padre, etiqueta, valor):
    return _e(padre, etiqueta, C.dos(valor), currencyID="COP")


def _direccion(padre, etiqueta, p: Parte):
    a = _e(padre, etiqueta)
    _e(a, "cbc:ID", p.municipio)
    _e(a, "cbc:CityName", p.ciudad)
    _e(a, "cbc:CountrySubentity", p.departamento)
    _e(a, "cbc:CountrySubentityCode", p.cod_departamento)
    _e(_e(a, "cac:AddressLine"), "cbc:Line", p.direccion or "Sin dirección")
    pais = _e(a, "cac:Country")
    _e(pais, "cbc:IdentificationCode", "CO")
    _e(pais, "cbc:Name", "Colombia", languageID="es")


def _id_fiscal(padre, etiqueta, p: Parte):
    attrs = {**DIAN, "schemeName": p.tipo_documento}
    if p.tipo_documento == "31":
        attrs["schemeID"] = p.dv
    return _e(padre, etiqueta, p.documento, **attrs)


def _parte(padre, etiqueta, p: Parte, prefijo=None):
    raiz = _e(padre, etiqueta)
    _e(raiz, "cbc:AdditionalAccountID", p.persona)
    party = _e(raiz, "cac:Party")
    _e(_e(party, "cac:PartyName"), "cbc:Name", p.nombre)
    _direccion(_e(party, "cac:PhysicalLocation"), "cac:Address", p)
    tax = _e(party, "cac:PartyTaxScheme")
    _e(tax, "cbc:RegistrationName", p.nombre)
    _id_fiscal(tax, "cbc:CompanyID", p)
    _e(tax, "cbc:TaxLevelCode", p.responsabilidades, listName="48")
    _direccion(tax, "cac:RegistrationAddress", p)
    esquema = _e(tax, "cac:TaxScheme")
    _e(esquema, "cbc:ID", p.tributo)
    _e(esquema, "cbc:Name", TRIBUTOS[p.tributo])
    legal = _e(party, "cac:PartyLegalEntity")
    _e(legal, "cbc:RegistrationName", p.nombre)
    _id_fiscal(legal, "cbc:CompanyID", p)
    if prefijo is not None:
        _e(_e(legal, "cac:CorporateRegistrationScheme"), "cbc:ID", prefijo)
    if p.correo or p.telefono:
        contacto = _e(party, "cac:Contact")
        if p.telefono:
            _e(contacto, "cbc:Telephone", p.telefono)
        if p.correo:
            _e(contacto, "cbc:ElectronicMail", p.correo)


def _impuestos(padre, impuestos):
    """Un TaxTotal por tributo (IVA, INC), con un subtotal por tarifa."""
    for codigo in ("01", "04"):
        grupos = [(pct, b, v) for (c, pct), (b, v) in impuestos.items() if c == codigo]
        if not grupos:
            continue
        tt = _e(padre, "cac:TaxTotal")
        _monto(tt, "cbc:TaxAmount", sum((v for _, _, v in grupos), Decimal("0")))
        for pct, base, valor in grupos:
            st = _e(tt, "cac:TaxSubtotal")
            _monto(st, "cbc:TaxableAmount", base)
            _monto(st, "cbc:TaxAmount", valor)
            cat = _e(st, "cac:TaxCategory")
            _e(cat, "cbc:Percent", C.dos(pct))
            esquema = _e(cat, "cac:TaxScheme")
            _e(esquema, "cbc:ID", codigo)
            _e(esquema, "cbc:Name", TRIBUTOS[codigo])


def factura(f: Factura, software_id, pin, ambiente, nit_software=None):
    """Devuelve (árbol XML sin firmar, cufe). La firma va en el segundo UBLExtension (placeholder)."""
    t = f.totales()
    e, a = f.emisor, f.adquirente
    codigo = C.cufe(f.id, f.fecha, f.hora, t["base"], t["iva"], t["inc"], 0, t["total"], e.documento, a.documento,
                    f.resolucion.clave_tecnica, ambiente)
    raiz = etree.Element(f"{{{NS[None]}}}Invoice", nsmap=NS)

    ext = _e(raiz, "ext:UBLExtensions")
    dian = _e(_e(_e(ext, "ext:UBLExtension"), "ext:ExtensionContent"), "sts:DianExtensions")
    control = _e(dian, "sts:InvoiceControl")
    _e(control, "sts:InvoiceAuthorization", f.resolucion.numero)
    periodo = _e(control, "sts:AuthorizationPeriod")
    _e(periodo, "cbc:StartDate", f.resolucion.vigencia_desde)
    _e(periodo, "cbc:EndDate", f.resolucion.vigencia_hasta)
    rango = _e(control, "sts:AuthorizedInvoices")
    if f.resolucion.prefijo:
        _e(rango, "sts:Prefix", f.resolucion.prefijo)
    _e(rango, "sts:From", f.resolucion.desde)
    _e(rango, "sts:To", f.resolucion.hasta)
    _e(_e(dian, "sts:InvoiceSource"), "cbc:IdentificationCode", "CO", listAgencyID="6",
       listAgencyName="United Nations Economic Commission for Europe",
       listSchemeURI="urn:oasis:names:specification:ubl:codelist:gc:CountryIdentificationCode-2.1")
    proveedor = _e(dian, "sts:SoftwareProvider")
    _e(proveedor, "sts:ProviderID", nit_software or e.documento, **DIAN, schemeID=e.dv, schemeName="31")
    _e(proveedor, "sts:SoftwareID", software_id, **DIAN)
    _e(dian, "sts:SoftwareSecurityCode", C.codigo_seguridad_software(software_id, pin, f.id), **DIAN)
    _e(_e(dian, "sts:AuthorizationProvider"), "sts:AuthorizationProviderID", NIT_DIAN, **DIAN, schemeID="4", schemeName="31")
    _e(dian, "sts:QRCode", C.texto_qr(f.id, f.fecha, f.hora, e.documento, a.documento, t["base"], t["iva"], t["inc"],
                                      t["total"], codigo, ambiente))
    firma = _e(_e(ext, "ext:UBLExtension"), "ext:ExtensionContent")
    _e(firma, "ds:Signature", Id="placeholder")

    _e(raiz, "cbc:UBLVersionID", "UBL 2.1")
    _e(raiz, "cbc:CustomizationID", f.tipo_operacion)
    _e(raiz, "cbc:ProfileID", "DIAN 2.1: Factura Electrónica de Venta")
    _e(raiz, "cbc:ProfileExecutionID", ambiente)
    _e(raiz, "cbc:ID", f.id)
    _e(raiz, "cbc:UUID", codigo, schemeID=ambiente, schemeName="CUFE-SHA384")
    _e(raiz, "cbc:IssueDate", f.fecha)
    _e(raiz, "cbc:IssueTime", f.hora)
    if f.vence:
        _e(raiz, "cbc:DueDate", f.vence)
    _e(raiz, "cbc:InvoiceTypeCode", f.tipo_factura)
    if f.nota:
        _e(raiz, "cbc:Note", f.nota)
    _e(raiz, "cbc:DocumentCurrencyCode", "COP", listAgencyID="6",
       listAgencyName="United Nations Economic Commission for Europe", listID="ISO 4217 Alpha")
    _e(raiz, "cbc:LineCountNumeric", len(f.lineas))
    _parte(raiz, "cac:AccountingSupplierParty", e, prefijo=f.resolucion.prefijo)
    _parte(raiz, "cac:AccountingCustomerParty", a)
    pago = _e(raiz, "cac:PaymentMeans")
    _e(pago, "cbc:ID", f.forma_pago)
    _e(pago, "cbc:PaymentMeansCode", f.medio_pago)
    if f.forma_pago == "2" and f.vence:
        _e(pago, "cbc:PaymentDueDate", f.vence)
    _impuestos(raiz, t["impuestos"])
    lmt = _e(raiz, "cac:LegalMonetaryTotal")
    _monto(lmt, "cbc:LineExtensionAmount", t["base"])
    _monto(lmt, "cbc:TaxExclusiveAmount", t["base"])
    _monto(lmt, "cbc:TaxInclusiveAmount", t["total"])
    _monto(lmt, "cbc:PayableAmount", t["total"])

    for i, l in enumerate(f.lineas, 1):
        il = _e(raiz, "cac:InvoiceLine")
        _e(il, "cbc:ID", i)
        _e(il, "cbc:InvoicedQuantity", C.dos(l.cantidad), unitCode=l.unidad)
        _monto(il, "cbc:LineExtensionAmount", l.base)
        imp = {}
        for codigo_imp, pct in (("01", l.iva), ("04", l.inc)):
            if codigo_imp == "01" or pct:
                imp[(codigo_imp, pct)] = (l.base, l.impuesto(pct))
        _impuestos(il, imp)
        item = _e(il, "cac:Item")
        _e(item, "cbc:Description", l.descripcion)
        _e(_e(item, "cac:StandardItemIdentification"), "cbc:ID", l.codigo or str(i), schemeID="999")
        precio = _e(il, "cac:Price")
        _monto(precio, "cbc:PriceAmount", l.precio)
        _e(precio, "cbc:BaseQuantity", C.dos(l.cantidad), unitCode=l.unidad)
    return raiz, codigo


def nombre_archivo(prefijo, nit, anio, consecutivo):
    """Nombre DIAN: prefijo (fv, nc, nd, z) + NIT 10 dígitos + 000 (software propio) + año 2 dígitos + consecutivo 8 hex."""
    return f"{prefijo}{int(nit):010d}000{anio % 100:02d}{consecutivo:08x}"
