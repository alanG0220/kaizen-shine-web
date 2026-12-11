"""
Conexión con la DIAN por su servicio web con el certificado de firma de la empresa (la vía oficial, sin portal ni
captcha). El mismo certificado que usa Facturación electrónica: Kaizen lo guarda cifrado y no se muestra.

Con él se descarga el XML de cualquier documento en el que la empresa sea emisora o receptora (GetXmlByDocumentKey)
y se consultan los eventos RADIAN de una factura (GetStatusEvent).
"""
import logging
import threading
import time

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from ..importador import Resultado, guardar_factura
from ..models import Documento, SincronizacionDIAN

log = logging.getLogger(__name__)
PAUSA_SEG = getattr(settings, "DIAN_CERTIFICADO_PAUSA_SEG", 0.3)
MAX_POR_CORRIDA = 500


class SinCertificado(Exception):
    pass


def certificado_de(empresa):
    """Certificado cargado de la empresa, o SinCertificado con la razón."""
    from facturacion_electronica.models import ConfiguracionEmisor
    from facturacion_electronica.motor.emision import certificado

    config = ConfiguracionEmisor.objects.filter(empresa=empresa).first()
    if config is None or not config.certificado_cifrado:
        raise SinCertificado("La empresa no tiene cargado su certificado de firma digital "
                             "(Facturación electrónica › Configuración).")
    if config.certificado_vence and config.certificado_vence < timezone.localdate():
        raise SinCertificado(f"El certificado de la empresa venció el {config.certificado_vence:%d/%m/%Y}.")
    return certificado(config)


def tiene_certificado(empresa):
    try:
        certificado_de(empresa)
        return True
    except Exception:  # noqa: BLE001
        return False


def _pendientes(sinc):
    """Recibidos sin XML del rango (los del listado sin fecha también, para no dejarlos por fuera)."""
    from django.db.models import Q

    return Documento.objects.filter(Q(fecha__gte=sinc.desde, fecha__lte=sinc.hasta) | Q(fecha__isnull=True),
                                    empresa=sinc.empresa, tiene_xml=False)


def traer_xml(sinc: SincronizacionDIAN, cufes=None):
    """Descarga con el certificado el XML de los documentos recibidos que aún no lo tienen (del rango de la corrida)."""
    from facturacion_electronica.motor import soap

    r = Resultado()
    sinc.estado = SincronizacionDIAN.Estado.EJECUTANDO
    sinc.save(update_fields=["estado"])
    try:
        cert = certificado_de(sinc.empresa)
        qs = _pendientes(sinc)
        if cufes is not None:
            qs = qs.filter(cufe__in=cufes)
        pendientes = list(qs.order_by("fecha")[:MAX_POR_CORRIDA])
        sinc.listados = len(pendientes)
        sinc.save(update_fields=["listados"])
        for i, doc in enumerate(pendientes, start=1):
            try:
                xml = soap.descargar_xml(doc.cufe, cert)
                if guardar_factura(sinc.empresa, f"DIAN {doc.prefijo}{doc.numero}", xml, r) is not None:
                    sinc.descargados += 1
            except soap.ErrorDIAN as e:
                r.errores.append(f"{doc.prefijo}{doc.numero}: {e}")
                if len(r.errores) >= 5 and sinc.descargados == 0:  # el certificado no sirve: no insistir
                    raise
            if PAUSA_SEG:
                time.sleep(PAUSA_SEG)
            if i % 10 == 0 or i == len(pendientes):
                sinc.procesados = i
                sinc.save(update_fields=["procesados", "descargados"])
        sinc.estado = SincronizacionDIAN.Estado.TERMINADA
    except SinCertificado as e:
        sinc.estado, sinc.mensaje = SincronizacionDIAN.Estado.ERROR, str(e)[:250]
    except Exception as e:  # noqa: BLE001 - el mensaje no lleva datos del certificado
        sinc.estado = SincronizacionDIAN.Estado.ERROR
        sinc.mensaje = f"La DIAN no respondió con el certificado: {e}"[:250]
        log.exception("Descarga con certificado %s falló", sinc.id)
    finally:
        sinc.nuevos, sinc.repetidos = r.nuevos, r.repetidos
        sinc.pendientes_sin_xml = _pendientes(sinc).count()
        sinc.errores = "\n".join(r.errores + r.avisos)[:5000]
        sinc.terminada = timezone.now()
        sinc.save()
    return sinc


def lanzar(sinc: SincronizacionDIAN):
    if getattr(settings, "DIAN_SINCRONO", False):
        return traer_xml(sinc)

    def correr():
        close_old_connections()
        try:
            traer_xml(SincronizacionDIAN.objects.select_related("empresa").get(pk=sinc.pk))
        finally:
            close_old_connections()

    threading.Thread(target=correr, name=f"xml-certificado-{sinc.pk}", daemon=True).start()
    return sinc
