"""
Emisión: credenciales cifradas de la empresa, numeración, XML, firma, ZIP, envío y registro.

Todo envío queda guardado (XML firmado + respuesta) aunque falle la conexión, para reintentar sin
volver a numerar. Un documento rechazado se corrige y se reenvía con el mismo número (validación previa).
"""
import base64
import hashlib
import io
import zipfile
from decimal import Decimal

from cryptography.fernet import Fernet
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import Ambiente, ConfiguracionEmisor, DocumentoElectronico, ResolucionNumeracion, TipoDocumentoElectronico
from . import firma as F
from . import soap as S
from . import ubl as U

# Resolución de pruebas que la DIAN asigna en el ambiente de habilitación (se puede cambiar en la app)
PRUEBAS = {"numero": "18760000001", "prefijo": "SETP", "desde": 990000000, "hasta": 995000000,
           "vigencia_desde": "2019-01-19", "vigencia_hasta": "2030-01-19",
           "clave_tecnica": "fc8eac422eba16e22ffd8c6f94b3f40a6e38162c"}


class ErrorEmision(Exception):
    pass


# --------------------------------------------------------------------------- cifrado
def _fernet():
    clave = getattr(settings, "FE_CLAVE_CIFRADO", "") or settings.SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"fe-dian:{clave}".encode()).digest()))


def cifrar(valor: bytes | str) -> str:
    if isinstance(valor, str):
        valor = valor.encode()
    return _fernet().encrypt(valor).decode()


def descifrar(texto: str) -> bytes:
    return _fernet().decrypt(texto.encode())


def guardar_credenciales(config: ConfiguracionEmisor, software_id=None, pin=None, p12=None, clave_p12=None, test_set_id=None):
    if p12 is not None:
        cert = F.cargar(p12, clave_p12 or "")  # valida antes de guardar
        config.certificado_cifrado = cifrar(base64.b64encode(p12))
        config.clave_certificado_cifrada = cifrar(clave_p12 or "")
        config.certificado_titular, config.certificado_vence = cert.titular[:300], cert.vence
    if software_id is not None:
        config.software_id = software_id.strip()
    if pin is not None:
        config.pin_cifrado = cifrar(pin.strip())
    if test_set_id is not None:
        config.test_set_id = test_set_id.strip()
    config.save()
    return config


def certificado(config: ConfiguracionEmisor):
    if not config.certificado_cifrado:
        raise ErrorEmision("Falta cargar el certificado de firma digital de la empresa.")
    return F.cargar(base64.b64decode(descifrar(config.certificado_cifrado)), descifrar(config.clave_certificado_cifrada).decode())


def pin(config):
    if not config.pin_cifrado or not config.software_id:
        raise ErrorEmision("Falta el ID del software y el PIN registrados en el portal de la DIAN.")
    return descifrar(config.pin_cifrado).decode()


def clave_tecnica(resolucion: ResolucionNumeracion):
    if not resolucion.clave_tecnica_cifrada:
        raise ErrorEmision(f"Falta la clave técnica de la resolución {resolucion.numero_resolucion}.")
    return descifrar(resolucion.clave_tecnica_cifrada).decode()


def faltantes(config: ConfiguracionEmisor):
    f = []
    if not config.software_id or not config.pin_cifrado:
        f.append("ID del software y PIN")
    if not config.certificado_cifrado:
        f.append("certificado de firma digital")
    elif config.certificado_vence and config.certificado_vence < timezone.localdate():
        f.append("certificado vigente (el actual está vencido)")
    return f


# --------------------------------------------------------------------------- emisor
def parte_empresa(empresa):
    from terceros.models import Tercero

    t = Tercero.objects.filter(nit=empresa.nit).first()
    resp = []
    if empresa.gran_contribuyente:
        resp.append("O-13")
    if empresa.autorretenedor:
        resp.append("O-15")
    if empresa.agente_retencion:
        resp.append("O-23")
    if empresa.regimen_simple:
        resp.append("O-47")
    sede = empresa.sedes.first() if hasattr(empresa, "sedes") else None
    return U.Parte(documento=empresa.nit, dv=empresa.dv or "", nombre=empresa.razon_social, persona="1",
                   responsabilidades=";".join(resp) or "R-99-PN", tributo="01",
                   municipio=(getattr(t, "municipio", "") or getattr(sede, "municipio", "") or "11001"),
                   direccion=getattr(t, "direccion", "") if t else "", correo=getattr(t, "correo", "") if t else "")


def resolucion_pruebas(config):
    r = ResolucionNumeracion.objects.filter(emisor=config, tipo_documento="01", numero_resolucion=PRUEBAS["numero"]).first()
    if r is None:
        r = ResolucionNumeracion.objects.create(
            emisor=config, tipo_documento="01", numero_resolucion=PRUEBAS["numero"], fecha_resolucion="2019-01-19",
            prefijo=PRUEBAS["prefijo"], desde=PRUEBAS["desde"], hasta=PRUEBAS["hasta"],
            vigencia_desde=PRUEBAS["vigencia_desde"], vigencia_hasta=PRUEBAS["vigencia_hasta"],
            clave_tecnica_cifrada=cifrar(PRUEBAS["clave_tecnica"]), activa=False)
    return r


def _resolucion_ubl(r: ResolucionNumeracion):
    return U.Resolucion(numero=r.numero_resolucion, desde=r.desde, hasta=r.hasta, prefijo=r.prefijo,
                        vigencia_desde=str(r.vigencia_desde), vigencia_hasta=str(r.vigencia_hasta), clave_tecnica=clave_tecnica(r))


@transaction.atomic
def siguiente_numero(resolucion: ResolucionNumeracion):
    r = ResolucionNumeracion.objects.select_for_update().get(pk=resolucion.pk)
    n = max(r.consecutivo_actual, r.desde - 1) + 1
    if n > r.hasta:
        raise ErrorEmision(f"Se agotó el rango de la resolución {r.numero_resolucion}. Solicite uno nuevo en la DIAN.")
    r.consecutivo_actual = n
    r.save(update_fields=["consecutivo_actual"])
    return n


def _zip(nombre_xml, contenido):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(nombre_xml, contenido)
    return b.getvalue()


def emitir_factura(empresa, resolucion: ResolucionNumeracion, adquirente: U.Parte, lineas, *, forma_pago="1", medio_pago="10",
                   vence="", nota="", set_pruebas=False, origen="", enviar=True):
    """Numera, arma, firma y envía una factura electrónica de venta. Devuelve el DocumentoElectronico."""
    config = empresa.config_fe
    ambiente = Ambiente.HABILITACION if set_pruebas else config.ambiente
    falta = faltantes(config)
    if falta:
        raise ErrorEmision("Para facturar electrónicamente falta: " + ", ".join(falta) + ".")
    if set_pruebas and not config.test_set_id:
        raise ErrorEmision("Falta el TestSetId del set de pruebas (portal DIAN de la empresa).")
    cert, pin_sw = certificado(config), pin(config)
    ahora = timezone.localtime()
    numero = siguiente_numero(resolucion)
    f = U.Factura(emisor=parte_empresa(empresa), adquirente=adquirente, resolucion=_resolucion_ubl(resolucion), numero=numero,
                  fecha=ahora.strftime("%Y-%m-%d"), hora=ahora.strftime("%H:%M:%S-05:00"), lineas=lineas,
                  forma_pago=forma_pago, medio_pago=medio_pago, vence=vence, nota=nota)
    raiz, cufe = U.factura(f, config.software_id, pin_sw, ambiente)
    xml = F.bytes_xml(F.firmar(raiz, cert))
    consecutivo = DocumentoElectronico.objects.filter(empresa=empresa, ambiente=ambiente, fecha__year=ahora.year).count() + 1
    base = U.nombre_archivo("", empresa.nit, ahora.year, consecutivo)
    doc = DocumentoElectronico.objects.create(
        empresa=empresa, tipo=TipoDocumentoElectronico.FACTURA_VENTA, ambiente=ambiente, resolucion=resolucion,
        prefijo=resolucion.prefijo, numero=numero, fecha=ahora, adquirente_documento=adquirente.documento,
        adquirente_nombre=adquirente.nombre, total=f.totales()["total"], cufe=cufe, nombre_archivo=f"fv{base}",
        xml_firmado=xml.decode("utf-8"), set_pruebas=set_pruebas, origen=origen)
    if enviar:
        transmitir(doc, cert)
    return doc


def transmitir(doc: DocumentoElectronico, cert=None):
    cert = cert or certificado(doc.empresa.config_fe)
    nombre_zip = f"z{doc.nombre_archivo[2:]}.zip"
    contenido = _zip(f"{doc.nombre_archivo}.xml", doc.xml_firmado.encode("utf-8"))
    try:
        if doc.set_pruebas:
            r = S.enviar_set_pruebas(nombre_zip, contenido, doc.empresa.config_fe.test_set_id, cert)
            doc.track_id, doc.estado = r.clave, DocumentoElectronico.Estado.ENVIADO
        else:
            r = S.enviar_documento(nombre_zip, contenido, cert, doc.ambiente)
            doc.estado = DocumentoElectronico.Estado.ACEPTADO if r.valido else DocumentoElectronico.Estado.RECHAZADO
            doc.track_id = r.clave or doc.cufe
        _guardar_respuesta(doc, r)
    except S.ErrorDIAN as e:
        doc.estado, doc.errores = DocumentoElectronico.Estado.ERROR, str(e)[:4000]
    doc.save()
    return doc


def _guardar_respuesta(doc, r: S.Respuesta):
    doc.respuesta = " · ".join(x for x in (r.codigo, r.descripcion, r.mensaje) if x)[:2000]
    doc.errores = "\n".join(r.errores)[:8000]
    if r.application_response:
        doc.application_response = r.application_response.decode("utf-8", "replace")


def consultar(doc: DocumentoElectronico):
    """Estado de un envío del set de pruebas (GetStatusZip) o de un documento (GetStatus)."""
    cert = certificado(doc.empresa.config_fe)
    try:
        r = S.estado_zip(doc.track_id, cert, doc.ambiente) if doc.set_pruebas else S.estado(doc.cufe, cert, doc.ambiente)
    except S.ErrorDIAN as e:
        doc.errores = str(e)[:4000]
        doc.save(update_fields=["errores", "actualizado"])
        return doc
    if r.codigo or r.valido:
        doc.estado = DocumentoElectronico.Estado.ACEPTADO if r.valido else DocumentoElectronico.Estado.RECHAZADO
    _guardar_respuesta(doc, r)
    doc.save()
    return doc


def set_de_pruebas(empresa, cantidad=8):
    """Envía facturas ficticias al set de pruebas de la empresa (ambiente de habilitación)."""
    config = empresa.config_fe
    r = resolucion_pruebas(config)
    adquirente = U.Parte(documento="222222222222", nombre="Consumidor final", tipo_documento="13", persona="2",
                         tributo="ZZ", responsabilidades="R-99-PN")
    docs = []
    for i in range(cantidad):
        lineas = [U.Linea(f"Producto de prueba {i + 1}", Decimal(1 + i % 3), Decimal(10000 * (i + 1)), codigo=f"P{i + 1:03d}",
                          iva=Decimal("19") if i % 2 == 0 else Decimal("0")),
                  U.Linea("Servicio de prueba", Decimal(1), Decimal(5000), codigo="S001", iva=Decimal("19"))]
        docs.append(emitir_factura(empresa, r, adquirente, lineas, set_pruebas=True, origen="set-pruebas"))
    return docs
