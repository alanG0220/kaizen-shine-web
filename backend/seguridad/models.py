from django.conf import settings
from django.db import models


class SegundoFactor(models.Model):
    """
    Segundo factor de autenticación (TOTP, RFC 6238): el código de 6 dígitos de una app como Google
    Authenticator o Microsoft Authenticator. El secreto se guarda cifrado; los códigos de respaldo, con hash.
    """

    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="segundo_factor")
    secreto_cifrado = models.TextField()
    activo = models.BooleanField(default=False)
    activado = models.DateTimeField(null=True, blank=True)
    ultimo_paso = models.BigIntegerField(default=0, help_text="Evita reutilizar el mismo código.")
    codigos_respaldo = models.JSONField(default=list, help_text="Hashes de los códigos de un solo uso.")
    fallidos = models.PositiveSmallIntegerField(default=0)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "segundo factor"
        verbose_name_plural = "segundos factores"

    def __str__(self):
        return f"{self.usuario} · {'activo' if self.activo else 'sin activar'}"
