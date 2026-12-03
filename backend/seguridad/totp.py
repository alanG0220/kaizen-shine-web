"""Segundo factor TOTP (RFC 6238) sin dependencias externas, con secreto cifrado y códigos de respaldo."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import timedelta
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core import signing
from django.db import transaction
from django.utils import timezone

from .models import SegundoFactor

PASO = 30
DIGITOS = 6
VENTANA = 1  # acepta el código anterior y el siguiente (relojes desfasados)
MAX_FALLIDOS = 5
BLOQUEO = timedelta(minutes=15)
EMISOR = "Kaizen"
SAL_DESAFIO = "kaizen.segundo-factor"
VIGENCIA_DESAFIO = 300  # segundos para escribir el código después de la contraseña


class ErrorSegundoFactor(Exception):
    pass


# --------------------------------------------------------------------------- cifrado del secreto
def _fernet():
    clave = getattr(settings, "SEGUNDO_FACTOR_CLAVE", "") or settings.SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"2fa:{clave}".encode()).digest()))


def cifrar(texto):
    return _fernet().encrypt(texto.encode()).decode()


def descifrar(texto):
    try:
        return _fernet().decrypt(texto.encode()).decode()
    except InvalidToken as e:
        raise ErrorSegundoFactor("No se pudo leer el segundo factor: pida al administrador que lo restablezca.") from e


# --------------------------------------------------------------------------- TOTP
def hotp(secreto_b32, contador, digitos=DIGITOS):
    clave = base64.b32decode(secreto_b32 + "=" * (-len(secreto_b32) % 8), casefold=True)
    h = hmac.new(clave, struct.pack(">Q", contador), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    valor = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % (10 ** digitos)
    return str(valor).zfill(digitos)


def paso_actual(ahora=None):
    return int((ahora if ahora is not None else time.time()) // PASO)


def nuevo_secreto():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def uri(usuario, secreto):
    cuenta = quote(f"{EMISOR}:{usuario.get_username()}", safe=":@")
    return f"otpauth://totp/{cuenta}?secret={secreto}&issuer={EMISOR}&digits={DIGITOS}&period={PASO}"


# --------------------------------------------------------------------------- desafío entre contraseña y código
def desafio(usuario, proposito):
    """Token firmado de corta vida: prueba que la contraseña ya se validó, sin entregar acceso."""
    return signing.dumps({"u": usuario.pk, "p": proposito}, salt=SAL_DESAFIO)


def leer_desafio(token, proposito):
    from django.contrib.auth import get_user_model

    try:
        datos = signing.loads(token or "", salt=SAL_DESAFIO, max_age=VIGENCIA_DESAFIO)
    except signing.SignatureExpired as e:
        raise ErrorSegundoFactor("Pasaron más de 5 minutos: vuelva a escribir su contraseña.") from e
    except signing.BadSignature as e:
        raise ErrorSegundoFactor("Solicitud no válida: vuelva a iniciar sesión.") from e
    if datos.get("p") != proposito:
        raise ErrorSegundoFactor("Solicitud no válida: vuelva a iniciar sesión.")
    usuario = get_user_model().objects.filter(pk=datos["u"], is_active=True).first()
    if usuario is None:
        raise ErrorSegundoFactor("Usuario no disponible.")
    return usuario


# --------------------------------------------------------------------------- reglas
def exigido(usuario):
    """Los operadores de la plataforma siempre; los demás, si su organización lo exige."""
    if usuario.is_superuser:
        return True
    perfil = getattr(usuario, "perfil", None)
    return bool(perfil and perfil.organizacion.exigir_segundo_factor)


def activo(usuario):
    return SegundoFactor.objects.filter(usuario=usuario, activo=True).exists()


def iniciar(usuario):
    """Genera (o regenera mientras no esté activo) el secreto para escanear en la app."""
    sf, _ = SegundoFactor.objects.get_or_create(usuario=usuario, defaults={"secreto_cifrado": cifrar(nuevo_secreto())})
    if sf.activo:
        raise ErrorSegundoFactor("El segundo factor ya está activo.")
    secreto = nuevo_secreto()
    sf.secreto_cifrado = cifrar(secreto)
    sf.save(update_fields=["secreto_cifrado"])
    return secreto, uri(usuario, secreto)


def _codigos_respaldo(n=8):
    return [f"{secrets.randbelow(10 ** 8):08d}" for _ in range(n)]


def _verificar(sf, codigo, ahora=None, permitir_respaldo=True):
    """
    Valida el código. Los intentos fallidos se guardan ANTES de responder con error (en su propia
    transacción): si se guardaran dentro de la transacción que falla, el bloqueo nunca se activaría.
    """
    with transaction.atomic():
        sf = SegundoFactor.objects.select_for_update().get(pk=sf.pk)
        momento = timezone.now()
        if sf.bloqueado_hasta and sf.bloqueado_hasta > momento:
            error = "Demasiados intentos fallidos: espere 15 minutos."
        else:
            error = None
            via = _comprobar(sf, codigo, ahora, permitir_respaldo)
            if via:
                return via
            sf.fallidos += 1
            if sf.fallidos >= MAX_FALLIDOS:
                sf.fallidos, sf.bloqueado_hasta = 0, momento + BLOQUEO
            sf.save(update_fields=["fallidos", "bloqueado_hasta"])
    raise ErrorSegundoFactor(error or "Código incorrecto.")


def _comprobar(sf, codigo, ahora, permitir_respaldo):
    codigo = "".join(c for c in str(codigo or "") if c.isdigit())
    secreto = descifrar(sf.secreto_cifrado)
    paso = paso_actual(ahora)
    if len(codigo) == DIGITOS:
        for p in range(paso - VENTANA, paso + VENTANA + 1):
            if p > sf.ultimo_paso and hmac.compare_digest(hotp(secreto, p), codigo):
                sf.ultimo_paso, sf.fallidos, sf.bloqueado_hasta = p, 0, None
                sf.save(update_fields=["ultimo_paso", "fallidos", "bloqueado_hasta"])
                return "app"
    if permitir_respaldo and len(codigo) == 8:
        for h in sf.codigos_respaldo:
            if check_password(codigo, h):
                sf.codigos_respaldo = [x for x in sf.codigos_respaldo if x != h]
                sf.fallidos, sf.bloqueado_hasta = 0, None
                sf.save(update_fields=["codigos_respaldo", "fallidos", "bloqueado_hasta"])
                return "respaldo"
    return None


def activar(usuario, codigo, ahora=None):
    """Confirma con el primer código de la app y entrega los códigos de respaldo (se muestran una sola vez)."""
    sf = SegundoFactor.objects.filter(usuario=usuario).first()
    if sf is None:
        raise ErrorSegundoFactor("Primero escanee el código QR.")
    if sf.activo:
        raise ErrorSegundoFactor("El segundo factor ya está activo.")
    _verificar(sf, codigo, ahora, permitir_respaldo=False)
    codigos = _codigos_respaldo()
    sf.refresh_from_db()
    sf.activo, sf.activado = True, timezone.now()
    sf.codigos_respaldo = [make_password(c) for c in codigos]
    sf.save()
    return codigos


def verificar(usuario, codigo, ahora=None):
    sf = SegundoFactor.objects.filter(usuario=usuario, activo=True).first()
    if sf is None:
        raise ErrorSegundoFactor("El usuario no tiene segundo factor activo.")
    return _verificar(sf, codigo, ahora)


def desactivar(usuario, codigo, ahora=None):
    if exigido(usuario):
        raise ErrorSegundoFactor("Su organización exige el segundo factor: no se puede desactivar.")
    verificar(usuario, codigo, ahora)
    SegundoFactor.objects.filter(usuario=usuario).delete()
