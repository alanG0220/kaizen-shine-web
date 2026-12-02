from django.db import models


class SolicitudContacto(models.Model):
    """Solicitudes del formulario de la página. Guarda la prueba de autorización (Ley 1581)."""

    nombre = models.CharField(max_length=100)
    empresa = models.CharField(max_length=120, blank=True)
    correo = models.EmailField(max_length=120)
    telefono = models.CharField(max_length=20)
    mensaje = models.TextField(max_length=1000)
    autoriza_datos = models.BooleanField(default=False)
    autorizado_en = models.DateTimeField(null=True, blank=True)
    texto_autorizacion = models.CharField(max_length=300, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    navegador = models.CharField(max_length=250, blank=True)
    correo_enviado = models.BooleanField(default=False)
    atendida = models.BooleanField(default=False)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creada"]
        verbose_name = "solicitud de contacto"
        verbose_name_plural = "solicitudes de contacto"

    def __str__(self):
        return f"{self.nombre} ({self.empresa or self.correo}) {self.creada:%Y-%m-%d}"
