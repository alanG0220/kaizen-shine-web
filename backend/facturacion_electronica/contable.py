"""
Contabilización de las facturas de venta electrónicas y de sus notas crédito y débito.

Se registra cuando la DIAN acepta el documento (no antes: una factura rechazada no existe). Los valores salen
del XML firmado, que es lo que la DIAN validó:
- Factura: débito a clientes (crédito) o a caja/banco (contado) por el total; crédito a ingresos por la base y a
  IVA e impoconsumo generados.
- Nota débito: igual que una factura, cruzada con el número de la factura que corrige.
- Nota crédito: al revés, contra devoluciones en ventas (o ingresos) y contra la cartera de la factura (o la
  caja si la factura fue de contado).
Las ventas del POS no pasan por aquí: se contabilizan con la venta.
"""
from datetime import date
from decimal import Decimal

from lxml import etree

from .models import DocumentoElectronico, TipoDocumentoElectronico
from .motor import ubl as U

CERO = Decimal("0")
NS = {"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
      "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"}


TARJETA = ("48", "49")  # medios de pago DIAN: tarjeta crédito y débito


def medio_de_pago(xml):
    raiz = etree.fromstring(xml if isinstance(xml, bytes) else xml.encode("utf-8"))
    return (raiz.findtext(".//cac:PaymentMeans/cbc:PaymentMeansCode", namespaces=NS) or "").strip()


def forma_y_vence(xml):
    """('1' contado | '2' crédito, fecha de vencimiento o None) desde el XML."""
    raiz = etree.fromstring(xml if isinstance(xml, bytes) else xml.encode("utf-8"))
    forma = raiz.findtext(".//cac:PaymentMeans/cbc:ID", namespaces=NS) or "1"
    vence = raiz.findtext(".//cac:PaymentMeans/cbc:PaymentDueDate", namespaces=NS)
    try:
        vence = date.fromisoformat(vence) if vence else None
    except ValueError:
        vence = None
    return forma.strip(), vence


def valores(xml):
    lineas = U.leer_lineas(xml if isinstance(xml, bytes) else xml.encode("utf-8"))
    base = sum((l.base for l in lineas), CERO)
    iva = sum((l.impuesto(l.iva) for l in lineas), CERO)
    inc = sum((l.impuesto(l.inc) for l in lineas), CERO)
    return base, iva, inc


def tercero_de(doc):
    from terceros.models import Tercero

    t = Tercero.objects.filter(nit=doc.adquirente_documento).first()
    return t or Tercero.objects.create(nit=doc.adquirente_documento, nombre=doc.adquirente_nombre[:250])


def contabilizable(doc):
    """Solo documentos reales: aceptados, en producción y que no vengan del POS ni del set de pruebas."""
    from .models import Ambiente

    return (doc.estado == DocumentoElectronico.Estado.ACEPTADO and not doc.set_pruebas
            and doc.ambiente == Ambiente.PRODUCCION and not doc.origen.startswith(("pos.", "set-pruebas")))


def asiento_documento(pk, Asiento):
    from contabilidad.models import Clase
    from contabilidad.servicios import Linea

    doc = DocumentoElectronico.objects.select_related("empresa", "referencia").get(pk=pk)
    if not contabilizable(doc):
        raise ValueError("Documento que no se contabiliza por aquí.")
    e = doc.empresa
    c = e.config_fe
    tipo = {TipoDocumentoElectronico.FACTURA_VENTA: "FV", TipoDocumentoElectronico.NOTA_CREDITO: "NC",
            TipoDocumentoElectronico.NOTA_DEBITO: "ND", TipoDocumentoElectronico.DOCUMENTO_SOPORTE: "DS"}.get(doc.tipo)
    if tipo is None:
        raise ValueError("Tipo de documento sin contabilización.")
    if tipo == "DS":
        return asiento_soporte(doc, Asiento)
    numero = f"{doc.prefijo}{doc.numero}"
    factura = doc if tipo == "FV" else doc.referencia
    cruce = f"{factura.prefijo}{factura.numero}" if factura else numero
    forma, vence = forma_y_vence(factura.xml_firmado if factura else doc.xml_firmado)
    base, iva, inc = valores(doc.xml_firmado)
    total = base + iva + inc
    tercero = tercero_de(doc)
    from django.utils import timezone

    fecha = timezone.localtime(doc.fecha).date()
    nombre = {"FV": "Factura", "NC": "Nota crédito", "ND": "Nota débito"}[tipo]
    descripcion = f"{nombre} {numero} · {doc.adquirente_nombre}"[:300]
    xml_pago = factura.xml_firmado if factura else doc.xml_firmado
    con_tarjeta = forma == "1" and medio_de_pago(xml_pago) in TARJETA and c.cuenta_tarjeta_id
    cuenta_pago = c.cuenta_cartera if forma == "2" else (c.cuenta_tarjeta if con_tarjeta else c.cuenta_contado)
    ingresos = (c.cuenta_devoluciones or c.cuenta_ingresos) if tipo == "NC" else c.cuenta_ingresos
    falta = [n for n, v in (("la cuenta de ingresos", ingresos),
                            ("la cuenta de clientes" if forma == "2" else "la cuenta de caja o banco", cuenta_pago),
                            ("la cuenta de IVA generado", c.cuenta_iva if iva else True),
                            ("la cuenta de impoconsumo", c.cuenta_inc if inc else True)) if not v]
    if falta:
        return Asiento(e, fecha, Clase.FACTURACION, descripcion, [],
                       error="Configure en Facturación electrónica → Cuentas contables: " + ", ".join(falta) + ".")
    if abs(total - doc.total) > Decimal("1"):
        return Asiento(e, fecha, Clase.FACTURACION, descripcion, [],
                       error=f"El XML suma {total} y el documento dice {doc.total}: revise el documento.")
    # Débitos y créditos de una factura; la nota crédito los invierte
    pago = Linea(cuenta=cuenta_pago, debito=total, tercero=tercero, documento=cruce,
                 vence=vence if forma == "2" else None, descripcion=descripcion)
    lineas = [pago, Linea(cuenta=ingresos, credito=base, tercero=tercero, documento=cruce, descripcion=descripcion)]
    if iva:
        lineas.append(Linea(cuenta=c.cuenta_iva, credito=iva, tercero=tercero, documento=cruce, descripcion=f"IVA {descripcion}"))
    if inc:
        lineas.append(Linea(cuenta=c.cuenta_inc, credito=inc, tercero=tercero, documento=cruce,
                            descripcion=f"Impoconsumo {descripcion}"))
    if tipo == "NC":
        for l in lineas:
            l.debito, l.credito = l.credito, l.debito
    return Asiento(e, fecha, Clase.FACTURACION, descripcion, lineas)


def asiento_soporte(doc, Asiento):
    """
    Documento soporte (compra a un no obligado): débito al gasto o costo (y al IVA descontable si lo hay); crédito a la
    retención en la fuente practicada y a la cuenta por pagar al vendedor por la diferencia.
    """
    from django.utils import timezone

    from contabilidad.models import Clase
    from contabilidad.servicios import Linea
    from empresas.models import CuentaPUC

    e, k = doc.empresa, doc.contable or {}
    cuenta = lambda clave: CuentaPUC.objects.filter(empresa=e, pk=k.get(clave), movimiento=True, activa=True).first() if k.get(clave) else None  # noqa: E731
    base, iva, _ = valores(doc.xml_firmado)
    retencion = Decimal(str(k.get("retefuente") or 0))
    numero = f"{doc.prefijo}{doc.numero}"
    fecha = timezone.localtime(doc.fecha).date()
    descripcion = f"Documento soporte {numero} · {doc.adquirente_nombre}"[:300]
    gasto, por_pagar, cta_ret, cta_iva = cuenta("gasto"), cuenta("por_pagar"), cuenta("cuenta_retefuente"), cuenta("cuenta_iva")
    falta = [n for n, v in (("la cuenta de gasto o costo", gasto), ("la cuenta por pagar", por_pagar),
                            ("la cuenta de retención en la fuente", cta_ret if retencion else True),
                            ("la cuenta de IVA descontable", cta_iva if iva else True)) if not v]
    if falta:
        return Asiento(e, fecha, Clase.CAUSACION, descripcion, [], error="Falta " + ", ".join(falta) + " del documento soporte.")
    tercero = tercero_de(doc)
    lineas = [Linea(cuenta=gasto, debito=base, tercero=tercero, documento=numero, descripcion=descripcion)]
    if iva:
        lineas.append(Linea(cuenta=cta_iva, debito=iva, tercero=tercero, documento=numero, descripcion=f"IVA {descripcion}"))
    if retencion:
        lineas.append(Linea(cuenta=cta_ret, credito=retencion, tercero=tercero, documento=numero, descripcion=f"Retención {descripcion}"))
    lineas.append(Linea(cuenta=por_pagar, credito=base + iva - retencion, tercero=tercero, documento=numero, descripcion=descripcion))
    return Asiento(e, fecha, Clase.CAUSACION, descripcion, lineas)


def al_cambiar_estado(doc):
    """Lo llama el motor cuando la DIAN responde: si quedó aceptado, se contabiliza (si la empresa lleva la
    contabilidad en Kaizen; si falta una cuenta, queda pendiente)."""
    if contabilizable(doc):
        from contabilidad.origenes import publicar

        publicar(f"fe.documento:{doc.pk}")


# --------------------------------------------------------------------------- cuentas sugeridas
SUGERIDAS = {"cuenta_ingresos": "4135", "cuenta_devoluciones": "417510", "cuenta_cartera": "130505",
             "cuenta_contado": "110505", "cuenta_tarjeta": "130505", "cuenta_iva": "240805", "cuenta_inc": "240825"}


def sugerir_cuentas(empresa):
    from contabilidad.activos import cuenta_de_movimiento

    from empresas.models import FormaPago

    sug = {campo: cuenta_de_movimiento(empresa, codigo) for campo, codigo in SUGERIDAS.items()}
    tarjeta = FormaPago.objects.filter(empresa=empresa, nombre="Tarjetas (datáfono)").select_related("cuenta").first()
    if tarjeta and tarjeta.cuenta:
        sug["cuenta_tarjeta"] = tarjeta.cuenta  # la auxiliar «Ventas con tarjeta» de la 1305
    return sug


def parte_tercero(t):
    """El adquirente de la factura a partir del tercero (dirección, municipio y responsabilidades del RUT)."""
    from tributario.models import Municipio

    natural = t.tipo_persona == "2" or (not t.tipo_persona and len(t.nit) < 9)
    m = Municipio.objects.filter(codigo_dane=t.municipio).first() if t.municipio else None
    codigos = [c.strip() for c in (t.responsabilidades or "").replace(",", ";").split(";") if c.strip()]
    validas = {"O-13", "O-15", "O-23", "O-47", "R-99-PN"}
    resp = [c if c.startswith(("O-", "R-")) else f"O-{c.zfill(2)}" for c in codigos]
    resp = [c for c in resp if c in validas] or ["R-99-PN"]
    datos = dict(documento=t.nit, dv=t.dv or "", nombre=t.nombre, tipo_documento="13" if natural else "31",
                 persona="2" if natural else "1", responsabilidades=";".join(resp), tributo="ZZ" if natural else "01",
                 direccion=t.direccion or "", correo=t.correo or "", telefono=t.telefono or "")
    if m:
        datos.update(municipio=m.codigo_dane, ciudad=m.nombre, departamento=m.departamento, cod_departamento=m.codigo_dane[:2])
    return U.Parte(**datos)
