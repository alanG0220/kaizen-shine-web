"""
Sincronización de documentos recibidos con la DIAN usando el token.

Corre en un hilo del mismo proceso para que el token no salga de la memoria
(no pasa por colas ni por la base de datos). El avance queda en SincronizacionDIAN
y la pantalla lo consulta.
"""
import logging
import threading
import time

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from ..importador import Resultado, guardar_factura, registrar_fila_listado
from ..models import Documento, SincronizacionDIAN
from .cliente import ErrorDIAN, TokenInvalido, VerificacionHumana, crear_cliente

log = logging.getLogger(__name__)
PAUSA_ENTRE_DESCARGAS_SEG = getattr(settings, "DIAN_PAUSA_SEG", 0.5)


def ejecutar(sinc: SincronizacionDIAN, token: str):
    cliente = crear_cliente(token, sinc.empresa.nit)
    del token  # desde aquí solo lo tiene el cliente
    r = Resultado()
    cufes = set()
    try:  # con certificado, el XML se descarga por el servicio web de la DIAN (sin captcha)
        from facturacion_electronica.motor import soap

        from .certificado import certificado_de

        cert = certificado_de(sinc.empresa)
    except Exception:  # noqa: BLE001
        cert = None
    sinc.estado = SincronizacionDIAN.Estado.EJECUTANDO
    sinc.save(update_fields=["estado"])
    try:
        recibidos = cliente.listar_recibidos(sinc.desde, sinc.hasta)
        sinc.listados = len(recibidos)
        sinc.save(update_fields=["listados"])
        for i, d in enumerate(recibidos, start=1):
            doc = registrar_fila_listado(sinc.empresa, d.como_fila(), r, cufes)
            if doc is not None and not doc.tiene_xml and (cert or cliente.descarga_xml):
                try:
                    xml = soap.descargar_xml(d.cufe, cert) if cert else cliente.descargar_xml(d.cufe)
                    guardar_factura(sinc.empresa, f"DIAN {d.prefijo}{d.folio}", xml, r)
                    sinc.descargados += 1
                    if PAUSA_ENTRE_DESCARGAS_SEG:
                        time.sleep(PAUSA_ENTRE_DESCARGAS_SEG)
                except TokenInvalido:
                    raise
                except ErrorDIAN as e:
                    r.errores.append(cliente.ocultar(e))
                except Exception as e:  # noqa: BLE001 - error del servicio web con certificado
                    r.errores.append(f"{d.prefijo}{d.folio}: {e}"[:300])
            if i % 10 == 0 or i == len(recibidos):
                sinc.procesados = i
                sinc.save(update_fields=["procesados", "descargados"])
        sinc.estado = SincronizacionDIAN.Estado.TERMINADA
    except TokenInvalido as e:
        sinc.estado = SincronizacionDIAN.Estado.ERROR
        texto = cliente.ocultar(e)
        sinc.mensaje = (texto if texto.startswith("Pegue el enlace") else
                        "La DIAN rechazó el token. Genere un token nuevo y pegue el enlace completo del correo.")
        log.warning("Sincronización %s: token rechazado (%s)", sinc.id, texto)
    except VerificacionHumana as e:
        sinc.estado = SincronizacionDIAN.Estado.ERROR
        sinc.mensaje = cliente.ocultar(e)[:250]
        log.warning("Sincronización %s: la DIAN pidió verificación humana", sinc.id)
    except Exception as e:  # noqa: BLE001 - se informa sin datos sensibles
        sinc.estado = SincronizacionDIAN.Estado.ERROR
        sinc.mensaje = cliente.ocultar(e)[:250]
        log.exception("Sincronización %s falló", sinc.id)
    finally:
        cliente.cerrar()
        sinc.nuevos, sinc.repetidos = r.nuevos, r.repetidos
        sinc.pendientes_sin_xml = Documento.objects.filter(
            empresa=sinc.empresa, cufe__in=cufes, tiene_xml=False
        ).count()
        sinc.errores = "\n".join(r.errores + r.avisos)[:5000]
        sinc.terminada = timezone.now()
        sinc.save()
    return sinc


def lanzar(sinc: SincronizacionDIAN, token: str):
    """Ejecuta en segundo plano (o en línea si DIAN_SINCRONO=True, como en las pruebas)."""
    if getattr(settings, "DIAN_SINCRONO", False):
        return ejecutar(sinc, token)

    def correr():
        close_old_connections()
        try:
            ejecutar(SincronizacionDIAN.objects.select_related("empresa").get(pk=sinc.pk), token)
        finally:
            close_old_connections()

    threading.Thread(target=correr, name=f"sinc-dian-{sinc.pk}", daemon=True).start()
    return sinc
