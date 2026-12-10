"""
CRM de Kaizen BG: prospectos (clientes potenciales) y su seguimiento hasta que contratan.

Lo usa solo el equipo de Kaizen (usuarios de plataforma). Un prospecto ganado se enlaza con la empresa creada en la
plataforma, para medir qué canal y qué módulos venden más.
"""
from django.conf import settings
from django.db import models


class Prospecto(models.Model):
    class Etapa(models.TextChoices):
        NUEVO = "NUE", "Nuevo"
        CONTACTADO = "CON", "Contactado"
        DEMO = "DEM", "Demostración"
        PROPUESTA = "PRO", "Propuesta enviada"
        NEGOCIACION = "NEG", "Negociación"
        GANADO = "GAN", "Ganado"
        PERDIDO = "PER", "Perdido"

    class Origen(models.TextChoices):
        REFERIDO = "REF", "Referido"
        FACEBOOK = "FB", "Facebook / Instagram"
        WHATSAPP = "WA", "WhatsApp"
        WEB = "WEB", "Página web"
        CLIENTE = "CLI", "Cliente actual (nuevo módulo o empresa)"
        EVENTO = "EVE", "Evento o visita"
        OTRO = "OTR", "Otro"

    nombre = models.CharField("Empresa o negocio", max_length=200)
    nit = models.CharField(max_length=20, blank=True)
    contacto = models.CharField(max_length=150, blank=True)
    cargo = models.CharField(max_length=100, blank=True)
    telefono = models.CharField(max_length=50, blank=True)
    correo = models.EmailField(blank=True)
    ciudad = models.CharField(max_length=100, blank=True)
    sector = models.CharField(max_length=100, blank=True, help_text="Restaurante, tienda, servicios…")
    sistema_actual = models.CharField(max_length=100, blank=True, help_text="SIIGO, World Office, Intuipos, Excel…")
    origen = models.CharField(max_length=3, choices=Origen.choices, default=Origen.OTRO)
    modulos = models.JSONField(default=list, blank=True, help_text="Códigos de los módulos que le interesan")
    empresas = models.PositiveIntegerField("Número de empresas o puntos", default=1)
    valor_mensual = models.DecimalField("Valor mensual estimado", max_digits=14, decimal_places=2, default=0)
    etapa = models.CharField(max_length=3, choices=Etapa.choices, default=Etapa.NUEVO)
    responsable = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    proxima_accion = models.CharField("Próxima acción", max_length=200, blank=True)
    fecha_proxima = models.DateField("Fecha de la próxima acción", null=True, blank=True)
    motivo_perdida = models.CharField(max_length=200, blank=True)
    notas = models.TextField(blank=True)
    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                help_text="La empresa creada en la plataforma cuando se gana")
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)
    cerrado = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["fecha_proxima", "-actualizado"]

    def __str__(self):
        return self.nombre


class Actividad(models.Model):
    class Tipo(models.TextChoices):
        LLAMADA = "LLA", "Llamada"
        WHATSAPP = "WA", "WhatsApp"
        CORREO = "COR", "Correo"
        REUNION = "REU", "Reunión"
        DEMO = "DEM", "Demostración"
        NOTA = "NOT", "Nota"
        ETAPA = "ETA", "Cambio de etapa"

    prospecto = models.ForeignKey(Prospecto, on_delete=models.CASCADE, related_name="actividades")
    tipo = models.CharField(max_length=3, choices=Tipo.choices, default=Tipo.NOTA)
    texto = models.TextField()
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha"]
