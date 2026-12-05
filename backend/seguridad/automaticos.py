"""
Respaldos automáticos: cada noche se guarda el respaldo completo de cada empresa activa, cifrado, en el
almacenamiento de archivos del servidor (Supabase Storage en producción; carpeta local en desarrollo).

- Ruta: respaldos/<id>-<nit>/<AAAA-MM-DD>.kzr (JSON comprimido y cifrado).
- Se conservan los últimos 30 días y, de los meses anteriores, el primer respaldo de cada mes durante un año.
- La clave de cifrado es RESPALDO_CLAVE (o, si no está, la SECRET_KEY de Django). Si se cambia, los respaldos
  anteriores solo se abren con la clave anterior: guárdela junto con las demás llaves.
- Los descarga el administrador desde Seguridad; se restauran con «manage.py restaurar_empresa».
"""
import base64
import gzip
import hashlib
import json
import os
import re
from datetime import date, timedelta

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils import timezone

from empresas.models import Empresa

from . import respaldo

CARPETA = "respaldos"
DIAS = 30
MESES = 12
NOMBRE = re.compile(r"^\d{4}-\d{2}-\d{2}\.kzr$")


def _fernet():
    clave = os.environ.get("RESPALDO_CLAVE") or settings.SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"kaizen-respaldo:{clave}".encode()).digest()))


def carpeta(empresa):
    return f"{CARPETA}/{empresa.pk}-{empresa.nit}"


def guardar(empresa, hoy=None):
    hoy = hoy or timezone.localdate()
    datos = respaldo.exportar(empresa)
    contenido = _fernet().encrypt(gzip.compress(json.dumps(datos, ensure_ascii=False, default=str).encode("utf-8")))
    ruta = f"{carpeta(empresa)}/{hoy:%Y-%m-%d}.kzr"
    if default_storage.exists(ruta):
        default_storage.delete(ruta)
    default_storage.save(ruta, ContentFile(contenido))
    return {"empresa": empresa.razon_social, "archivo": ruta, "registros": len(datos["objetos"]), "bytes": len(contenido)}


def listar(empresa):
    try:
        _, archivos = default_storage.listdir(carpeta(empresa))
    except FileNotFoundError:
        return []
    return sorted((a for a in archivos if NOMBRE.match(a)), reverse=True)


def conservar(nombres, hoy):
    """Qué respaldos se quedan: los de los últimos 30 días y el primero de cada mes del último año."""
    fechas = sorted(date.fromisoformat(n[:10]) for n in nombres)
    quedan = {f for f in fechas if f > hoy - timedelta(days=DIAS)}
    limite = (hoy.replace(day=1) - timedelta(days=MESES * 31)).replace(day=1)
    primeros = {}
    for f in fechas:
        if f >= limite:
            primeros.setdefault((f.year, f.month), f)
    return {f"{f:%Y-%m-%d}.kzr" for f in quedan | set(primeros.values())}


def podar(empresa, hoy=None):
    hoy = hoy or timezone.localdate()
    nombres = listar(empresa)
    quedan = conservar(nombres, hoy)
    borrados = [n for n in nombres if n not in quedan]
    for n in borrados:
        default_storage.delete(f"{carpeta(empresa)}/{n}")
    return borrados


def abrir(empresa, nombre):
    """El respaldo descifrado (JSON), listo para descargar o restaurar."""
    if not NOMBRE.match(nombre):
        raise FileNotFoundError(nombre)
    with default_storage.open(f"{carpeta(empresa)}/{nombre}", "rb") as f:
        return gzip.decompress(_fernet().decrypt(f.read()))


def respaldar_todas(hoy=None):
    hoy = hoy or timezone.localdate()
    hechos, errores = [], []
    for e in Empresa.objects.filter(activa=True, es_plantilla=False).order_by("pk"):
        try:
            hechos.append(guardar(e, hoy))
            podar(e, hoy)
        except Exception as err:  # noqa: BLE001 — una empresa que falla no detiene las demás
            errores.append(f"{e.razon_social}: {err}")
    return {"fecha": hoy.isoformat(), "respaldos": hechos, "errores": errores}
