"""Códigos del Anexo técnico 1.9 de la DIAN. El CUFE se verifica con el ejemplo oficial en las pruebas."""
import hashlib
from decimal import ROUND_HALF_UP, Decimal

AMBIENTE_PRODUCCION, AMBIENTE_PRUEBAS = "1", "2"
URL_QR = {AMBIENTE_PRODUCCION: "https://catalogo-vpfe.dian.gov.co/document/searchqr?documentkey=",
          AMBIENTE_PRUEBAS: "https://catalogo-vpfe-hab.dian.gov.co/document/searchqr?documentkey="}


def dos(v):
    """Valor con punto decimal y dos decimales, como lo exige el anexo (1500000.00)."""
    return str(Decimal(v or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def sha384(texto):
    return hashlib.sha384(texto.encode("utf-8")).hexdigest()


def _base(numero, fecha, hora, valor, iva, inc, ica, total, nit_emisor, doc_adquirente):
    return (f"{numero}{fecha}{hora}{dos(valor)}01{dos(iva)}04{dos(inc)}03{dos(ica)}{dos(total)}"
            f"{nit_emisor}{doc_adquirente}")


def cufe(numero, fecha, hora, valor, iva, inc, ica, total, nit_emisor, doc_adquirente, clave_tecnica, ambiente):
    """
    SHA-384(NumFac + FecFac + HorFac + ValFac + 01 + ValImp1 + 04 + ValImp2 + 03 + ValImp3 + ValTot +
    NitOFE + NumAdq + ClTec + TipoAmbiente). fecha AAAA-MM-DD; hora HH:MM:SS-05:00; ValFac sin impuestos.
    """
    return sha384(_base(numero, fecha, hora, valor, iva, inc, ica, total, nit_emisor, doc_adquirente)
                  + f"{clave_tecnica}{ambiente}")


def cude(numero, fecha, hora, valor, iva, inc, ica, total, nit_emisor, doc_adquirente, pin_software, ambiente):
    """Notas crédito/débito y documento soporte: igual al CUFE pero con el PIN del software en lugar de la clave técnica."""
    return sha384(_base(numero, fecha, hora, valor, iva, inc, ica, total, nit_emisor, doc_adquirente)
                  + f"{pin_software}{ambiente}")


def codigo_seguridad_software(software_id, pin, numero):
    """SoftwareSecurityCode = SHA-384(Id Software + Pin + número del documento con prefijo)."""
    return sha384(f"{software_id}{pin}{numero}")


def texto_qr(numero, fecha, hora, nit_emisor, doc_adquirente, valor, iva, otros, total, codigo, ambiente):
    return "\n".join([
        f"NumFac: {numero}", f"FecFac: {fecha}", f"HorFac: {hora}", f"NitFac: {nit_emisor}", f"DocAdq: {doc_adquirente}",
        f"ValFac: {dos(valor)}", f"ValIva: {dos(iva)}", f"ValOtroIm: {dos(otros)}", f"ValTolFac: {dos(total)}",
        f"CUFE: {codigo}", f"QRCode: {URL_QR[ambiente]}{codigo}"])


def cude_evento(numero, fecha, hora, nit_genera, nit_recibe, codigo_respuesta, id_documento, tipo_documento, pin_software):
    """
    CUDE de un evento (ApplicationResponse), anexo técnico 1.9 §11.5:
    SHA-384(Num_DE + Fec_Emi + Hor_Emi + NitFE + DocAdq + ResponseCode + ID + DocumentTypeCode + Software-PIN).
    NitFE = quien genera el evento; DocAdq = quien lo recibe; ID y DocumentTypeCode = la factura referenciada.
    """
    return sha384(f"{numero}{fecha}{hora}{nit_genera}{nit_recibe}{codigo_respuesta}{id_documento}{tipo_documento}{pin_software}")


def cuds(numero, fecha, hora, valor, iva, total, doc_vendedor, nit_adquirente, pin_software, ambiente):
    """
    Documento soporte en adquisiciones a no obligados (Res. 167 de 2021, anexo 1.1):
    SHA-384(NumDS + FecDS + HorDS + ValDS + CodImp(01) + ValImp + ValTol + NumSNO + NITABS + Software-PIN + TipoAmbie).
    NumSNO = documento del vendedor no obligado; NITABS = NIT de la empresa que compra (quien emite el documento).
    """
    return sha384(f"{numero}{fecha}{hora}{dos(valor)}01{dos(iva)}{dos(total)}{doc_vendedor}{nit_adquirente}{pin_software}{ambiente}")


def texto_qr_ds(numero, fecha, hora, doc_vendedor, nit_adquirente, valor, iva, total, codigo, ambiente):
    return "\n".join([
        f"NumDS: {numero}", f"FecDS: {fecha}", f"HorDS: {hora}", f"NumSNO: {doc_vendedor}", f"DocABS: {nit_adquirente}",
        f"ValDS: {dos(valor)}", f"ValIva: {dos(iva)}", f"ValTolDS: {dos(total)}", f"CUDS: {codigo}",
        f"QRCode: {URL_QR[ambiente]}{codigo}"])
