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
    None: "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",  # la raíz cambia en notas (CreditNote-2, DebitNote-2)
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


# Notas crédito (91) y débito (92) que corrigen una factura electrónica: conceptos de la DIAN (tabla 13.2.4/13.2.5)
CONCEPTOS_NC = {"1": "Devolución parcial de los bienes o no aceptación parcial del servicio", "2": "Anulación de factura electrónica",
                "3": "Rebaja o descuento parcial o total", "4": "Ajuste de precio",
                "5": "Descuento comercial por pronto pago", "6": "Descuento comercial por volumen de ventas"}
CONCEPTOS_ND = {"1": "Intereses", "2": "Gastos por cobrar", "3": "Cambio del valor", "4": "Otros"}

# Lo que cambia entre factura, nota crédito y nota débito
CLASES = {
    "FV": {"raiz": "Invoice", "perfil": "DIAN 2.1: Factura Electrónica de Venta", "linea": "InvoiceLine",
           "cantidad": "InvoicedQuantity", "total": "LegalMonetaryTotal", "esquema": "CUFE-SHA384"},
    "NC": {"raiz": "CreditNote", "perfil": "DIAN 2.1: Nota Crédito de Factura Electrónica de Venta", "linea": "CreditNoteLine",
           "cantidad": "CreditedQuantity", "total": "LegalMonetaryTotal", "esquema": "CUDE-SHA384", "personalizacion": "20"},
    # Documento soporte en adquisiciones a no obligados: el vendedor es el «proveedor» (AccountingSupplierParty) y la
    # empresa que compra es quien lo emite (AccountingCustomerParty, SoftwareProvider).
    "DS": {"raiz": "Invoice", "perfil": "DIAN 2.1: documento soporte en adquisiciones efectuadas a no obligados a facturar.",
           "linea": "InvoiceLine", "cantidad": "InvoicedQuantity", "total": "LegalMonetaryTotal", "esquema": "CUDS-SHA384"},
    "ND": {"raiz": "DebitNote", "perfil": "DIAN 2.1: Nota Débito de Factura Electrónica de Venta", "linea": "DebitNoteLine",
           "cantidad": "DebitedQuantity", "total": "RequestedMonetaryTotal", "esquema": "CUDE-SHA384", "personalizacion": "30"},
}


@dataclass
class Referencia:
    """Factura que corrige la nota."""
    numero: str  # con prefijo
    cufe: str
    fecha: str  # AAAA-MM-DD


@dataclass
class Nota(Factura):
    clase: str = "NC"  # NC o ND
    referencia: Referencia = None
    concepto: str = "2"
    descripcion: str = ""
    prefijo_nota: str = ""

    @property
    def id(self):
        return f"{self.prefijo_nota}{self.numero}"


def _e(padre, etiqueta, texto=None, **attrs):
    pref, nombre = etiqueta.split(":") if ":" in etiqueta else (None, etiqueta)
    el = etree.SubElement(padre, f"{{{padre.nsmap[None] if pref is None else NS[pref]}}}{nombre}")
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


def _raiz(clase):
    nsmap = {**NS, None: f"urn:oasis:names:specification:ubl:schema:xsd:{CLASES[clase]['raiz']}-2"}
    return etree.Element(f"{{{nsmap[None]}}}{CLASES[clase]['raiz']}", nsmap=nsmap)


def factura(f: Factura, software_id, pin, ambiente, nit_software=None):
    """Factura de venta: devuelve (árbol XML sin firmar, cufe). La firma va en el segundo UBLExtension."""
    return _documento(f, "FV", software_id, pin, ambiente, nit_software)


def documento_soporte(f: Factura, software_id, pin, ambiente, nit_software=None):
    """Documento soporte: f.emisor = vendedor no obligado, f.adquirente = la empresa. tipo_operacion 10 residente, 11 no residente."""
    return _documento(f, "DS", software_id, pin, ambiente, nit_software)


def nota(n: Nota, software_id, pin, ambiente, nit_software=None):
    """Nota crédito o débito sobre una factura: devuelve (árbol XML sin firmar, cude)."""
    if n.clase not in ("NC", "ND") or n.referencia is None:
        raise ValueError("La nota debe ser NC o ND y referenciar una factura.")
    conceptos = CONCEPTOS_NC if n.clase == "NC" else CONCEPTOS_ND
    if n.concepto not in conceptos:
        raise ValueError(f"Concepto {n.concepto} no válido para {n.clase}.")
    return _documento(n, n.clase, software_id, pin, ambiente, nit_software)


def _documento(f, clase, software_id, pin, ambiente, nit_software=None):
    c = CLASES[clase]
    t = f.totales()
    e, a = f.emisor, f.adquirente
    datos = (f.id, f.fecha, f.hora, t["base"], t["iva"], t["inc"], 0, t["total"], e.documento, a.documento)
    if clase == "DS":
        codigo = C.cuds(f.id, f.fecha, f.hora, t["base"], t["iva"], t["total"], e.documento, a.documento, pin, ambiente)
    else:
        codigo = C.cufe(*datos, f.resolucion.clave_tecnica, ambiente) if clase == "FV" else C.cude(*datos, pin, ambiente)
    software = a if clase == "DS" else e  # quien emite el documento ante la DIAN
    raiz = _raiz(clase)

    ext = _e(raiz, "ext:UBLExtensions")
    dian = _e(_e(_e(ext, "ext:UBLExtension"), "ext:ExtensionContent"), "sts:DianExtensions")
    if clase in ("FV", "DS"):  # la factura y el documento soporte llevan su resolución de numeración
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
    _e(proveedor, "sts:ProviderID", nit_software or software.documento, **DIAN, schemeID=software.dv, schemeName="31")
    _e(proveedor, "sts:SoftwareID", software_id, **DIAN)
    _e(dian, "sts:SoftwareSecurityCode", C.codigo_seguridad_software(software_id, pin, f.id), **DIAN)
    _e(_e(dian, "sts:AuthorizationProvider"), "sts:AuthorizationProviderID", NIT_DIAN, **DIAN, schemeID="4", schemeName="31")
    if clase == "DS":
        _e(dian, "sts:QRCode", C.texto_qr_ds(f.id, f.fecha, f.hora, e.documento, a.documento, t["base"], t["iva"], t["total"],
                                             codigo, ambiente))
    else:
        _e(dian, "sts:QRCode", C.texto_qr(f.id, f.fecha, f.hora, e.documento, a.documento, t["base"], t["iva"], t["inc"],
                                          t["total"], codigo, ambiente))
    firma = _e(_e(ext, "ext:UBLExtension"), "ext:ExtensionContent")
    _e(firma, "ds:Signature", Id="placeholder")

    _e(raiz, "cbc:UBLVersionID", "UBL 2.1")
    _e(raiz, "cbc:CustomizationID", f.tipo_operacion if clase in ("FV", "DS") else c["personalizacion"])
    _e(raiz, "cbc:ProfileID", c["perfil"])
    _e(raiz, "cbc:ProfileExecutionID", ambiente)
    _e(raiz, "cbc:ID", f.id)
    _e(raiz, "cbc:UUID", codigo, schemeID=ambiente, schemeName=c["esquema"])
    _e(raiz, "cbc:IssueDate", f.fecha)
    _e(raiz, "cbc:IssueTime", f.hora)
    if clase in ("FV", "DS"):
        if f.vence:
            _e(raiz, "cbc:DueDate", f.vence)
        _e(raiz, "cbc:InvoiceTypeCode", "05" if clase == "DS" else f.tipo_factura)
    elif clase == "NC":
        _e(raiz, "cbc:CreditNoteTypeCode", "91")
    if f.nota:
        _e(raiz, "cbc:Note", f.nota)
    _e(raiz, "cbc:DocumentCurrencyCode", "COP", listAgencyID="6",
       listAgencyName="United Nations Economic Commission for Europe", listID="ISO 4217 Alpha")
    _e(raiz, "cbc:LineCountNumeric", len(f.lineas))
    if clase in ("NC", "ND"):
        conceptos = CONCEPTOS_NC if clase == "NC" else CONCEPTOS_ND
        disc = _e(raiz, "cac:DiscrepancyResponse")
        _e(disc, "cbc:ReferenceID", f.referencia.numero)
        _e(disc, "cbc:ResponseCode", f.concepto)
        _e(disc, "cbc:Description", f.descripcion or conceptos[f.concepto])
        ref = _e(_e(raiz, "cac:BillingReference"), "cac:InvoiceDocumentReference")
        _e(ref, "cbc:ID", f.referencia.numero)
        _e(ref, "cbc:UUID", f.referencia.cufe, schemeName="CUFE-SHA384")
        _e(ref, "cbc:IssueDate", f.referencia.fecha)
    _parte(raiz, "cac:AccountingSupplierParty", e, prefijo=f.resolucion.prefijo if clase == "FV" else None)
    _parte(raiz, "cac:AccountingCustomerParty", a)
    pago = _e(raiz, "cac:PaymentMeans")
    _e(pago, "cbc:ID", f.forma_pago)
    _e(pago, "cbc:PaymentMeansCode", f.medio_pago)
    if f.forma_pago == "2" and f.vence:
        _e(pago, "cbc:PaymentDueDate", f.vence)
    _impuestos(raiz, t["impuestos"])
    lmt = _e(raiz, f"cac:{c['total']}")
    _monto(lmt, "cbc:LineExtensionAmount", t["base"])
    _monto(lmt, "cbc:TaxExclusiveAmount", t["base"])
    _monto(lmt, "cbc:TaxInclusiveAmount", t["total"])
    _monto(lmt, "cbc:PayableAmount", t["total"])

    for i, l in enumerate(f.lineas, 1):
        il = _e(raiz, f"cac:{c['linea']}")
        _e(il, "cbc:ID", i)
        _e(il, f"cbc:{c['cantidad']}", C.dos(l.cantidad), unitCode=l.unidad)
        _monto(il, "cbc:LineExtensionAmount", l.base)
        if clase == "DS":  # forma de generación: 1 por operación (2 = acumulado semanal)
            periodo = _e(il, "cac:InvoicePeriod")
            _e(periodo, "cbc:StartDate", f.fecha)
            _e(periodo, "cbc:DescriptionCode", "1")
            _e(periodo, "cbc:Description", "Por operación")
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


# --------------------------------------------------------------------------- lectura de una factura emitida
def _txt(nodo, ruta):
    x = nodo.find(ruta, NS_LECTURA)
    return x.text if x is not None and x.text else ""


NS_LECTURA = {"cac": NS["cac"], "cbc": NS["cbc"]}


def leer_adquirente(xml_bytes):
    """Parte del adquirente tal como quedó en el XML de la factura (para que la nota lo repita igual)."""
    raiz = etree.fromstring(xml_bytes)
    cliente = raiz.find("cac:AccountingCustomerParty", NS_LECTURA)
    party = cliente.find("cac:Party", NS_LECTURA)
    tax = party.find("cac:PartyTaxScheme", NS_LECTURA)
    cid = tax.find("cbc:CompanyID", NS_LECTURA)
    dirx = tax.find("cac:RegistrationAddress", NS_LECTURA)
    return Parte(documento=cid.text, tipo_documento=cid.get("schemeName", "13"), dv=cid.get("schemeID", ""),
                 nombre=_txt(tax, "cbc:RegistrationName"), persona=_txt(cliente, "cbc:AdditionalAccountID") or "2",
                 responsabilidades=_txt(tax, "cbc:TaxLevelCode") or "R-99-PN", tributo=_txt(tax, "cac:TaxScheme/cbc:ID") or "ZZ",
                 municipio=_txt(dirx, "cbc:ID") or "11001", ciudad=_txt(dirx, "cbc:CityName") or "Bogotá, D.C.",
                 departamento=_txt(dirx, "cbc:CountrySubentity") or "Bogotá",
                 cod_departamento=_txt(dirx, "cbc:CountrySubentityCode") or "11",
                 direccion=_txt(dirx, "cac:AddressLine/cbc:Line"), correo=_txt(party, "cac:Contact/cbc:ElectronicMail"),
                 telefono=_txt(party, "cac:Contact/cbc:Telephone"))


def leer_lineas(xml_bytes):
    """Líneas de una factura, nota crédito o nota débito (para anular la factura o contabilizar el documento)."""
    raiz = etree.fromstring(xml_bytes)
    lineas = []
    for nodo, campo in (("cac:InvoiceLine", "cbc:InvoicedQuantity"), ("cac:CreditNoteLine", "cbc:CreditedQuantity"),
                        ("cac:DebitNoteLine", "cbc:DebitedQuantity")):
        lineas += _lineas_de(raiz.findall(nodo, NS_LECTURA), campo)
    return lineas


def _lineas_de(nodos, campo_cantidad):
    lineas = []
    for il in nodos:
        cantidad = il.find(campo_cantidad, NS_LECTURA)
        pct = {sub.findtext("cac:TaxCategory/cac:TaxScheme/cbc:ID", namespaces=NS_LECTURA):
               Decimal(sub.findtext("cac:TaxCategory/cbc:Percent", namespaces=NS_LECTURA) or "0")
               for sub in il.findall("cac:TaxTotal/cac:TaxSubtotal", NS_LECTURA)}
        lineas.append(Linea(descripcion=_txt(il, "cac:Item/cbc:Description"), cantidad=Decimal(cantidad.text),
                            precio=Decimal(_txt(il, "cac:Price/cbc:PriceAmount")), unidad=cantidad.get("unitCode", "94"),
                            codigo=_txt(il, "cac:Item/cac:StandardItemIdentification/cbc:ID"),
                            iva=pct.get("01", Decimal("0")), inc=pct.get("04", Decimal("0"))))
    return lineas


def nombre_archivo(prefijo, nit, anio, consecutivo):
    """Nombre DIAN: prefijo (fv, nc, nd, z) + NIT 10 dígitos + 000 (software propio) + año 2 dígitos + consecutivo 8 hex."""
    return f"{prefijo}{int(nit):010d}000{anio % 100:02d}{consecutivo:08x}"
