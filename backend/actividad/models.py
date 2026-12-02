"""
Rastreo de actividad para evaluar productividad del personal.

- SesionTrabajo: desde que el usuario entra hasta que sale o deja de enviar latidos.
  Distingue tiempo CONECTADO (pestaña abierta) de tiempo ACTIVO (con mouse/teclado
  en los últimos 2 minutos y la pestaña visible).
- Evento: cada tarea (cargar, ver/revisar, corregir, aprobar, exportar...), con
  empresa, documento y duración cuando aplica.

Estos registros no se editan ni se borran desde la aplicación.
Uso con fines de evaluación laboral: informar al personal (política de datos, Ley 1581).
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

# Si no llega un latido en este tiempo, la sesión se considera cerrada.
INACTIVIDAD_CIERRE_SEG = 5 * 60
# Máximo que suma un latido (evita contar horas si el equipo se suspende).
MAX_SEG_POR_LATIDO = 90


class SesionTrabajo(models.Model):
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sesiones")
    inicio = models.DateTimeField(default=timezone.now)
    ultimo_latido = models.DateTimeField(default=timezone.now)
    fin = models.DateTimeField(null=True, blank=True)
    motivo_fin = models.CharField(max_length=20, blank=True)  # salir, inactividad, nueva_sesion
    segundos_conectado = models.PositiveIntegerField(default=0)
    segundos_activo = models.PositiveIntegerField(default=0)
    ip = models.GenericIPAddressField(null=True, blank=True)
    navegador = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-inicio"]
        indexes = [models.Index(fields=["usuario", "inicio"])]
        verbose_name = "sesión de trabajo"
        verbose_name_plural = "sesiones de trabajo"

    def __str__(self):
        return f"{self.usuario} {self.inicio:%Y-%m-%d %H:%M}"

    @property
    def abierta(self):
        return self.fin is None

    def latido(self, activo: bool, ahora=None, empresa=None):
        ahora = ahora or timezone.now()
        if self.fin:
            return False
        delta = (ahora - self.ultimo_latido).total_seconds()
        if delta > INACTIVIDAD_CIERRE_SEG:
            self.cerrar("inactividad", self.ultimo_latido)
            return False
        suma = int(min(max(delta, 0), MAX_SEG_POR_LATIDO))
        self.segundos_conectado += suma
        if activo:
            self.segundos_activo += suma
        self.ultimo_latido = ahora
        self.save(update_fields=["segundos_conectado", "segundos_activo", "ultimo_latido"])
        if empresa is not None and suma:
            t, _ = TiempoEmpresa.objects.get_or_create(sesion=self, empresa=empresa)
            t.segundos_conectado += suma
            if activo:
                t.segundos_activo += suma
            t.save(update_fields=["segundos_conectado", "segundos_activo"])
        return True

    def cerrar(self, motivo, cuando=None):
        if self.fin:
            return
        self.fin = cuando or timezone.now()
        self.motivo_fin = motivo
        self.save(update_fields=["fin", "motivo_fin"])


class TiempoEmpresa(models.Model):
    """Reparto del tiempo de una sesión entre las empresas en las que trabajó el usuario."""

    sesion = models.ForeignKey(SesionTrabajo, on_delete=models.CASCADE, related_name="tiempos")
    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.PROTECT, related_name="tiempos")
    segundos_conectado = models.PositiveIntegerField(default=0)
    segundos_activo = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [("sesion", "empresa")]


class Evento(models.Model):
    class Accion(models.TextChoices):
        ENTRAR = "entrar", "Inició sesión"
        SALIR = "salir", "Cerró sesión"
        CARGAR = "cargar", "Cargó documentos"
        VER = "ver", "Revisó documento"
        CORREGIR = "corregir", "Corrigió propuesta"
        MARCAR_REVISADO = "revisado", "Marcó revisado"
        APROBAR = "aprobar", "Aprobó"
        PENDIENTE = "pendiente", "Marcó pendiente"
        EXPORTAR = "exportar", "Exportó"
        REGLA = "regla", "Creó/aprobó regla"
        RADIAN = "radian", "Envió eventos RADIAN"

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="eventos")
    sesion = models.ForeignKey(SesionTrabajo, on_delete=models.SET_NULL, null=True, blank=True, related_name="eventos")
    momento = models.DateTimeField(default=timezone.now)
    accion = models.CharField(max_length=10, choices=Accion.choices)
    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.PROTECT, null=True, blank=True)
    documento = models.ForeignKey("documentos.Documento", on_delete=models.SET_NULL, null=True, blank=True)
    cantidad = models.PositiveIntegerField(default=1)  # ej. documentos en una carga o aprobación en lote
    duracion_seg = models.PositiveIntegerField(null=True, blank=True)
    detalle = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-momento"]
        indexes = [models.Index(fields=["usuario", "momento"]), models.Index(fields=["empresa", "momento"])]

    def __str__(self):
        return f"{self.momento:%Y-%m-%d %H:%M} {self.usuario} {self.get_accion_display()}"


def registrar(usuario, accion, empresa=None, documento=None, cantidad=1, duracion_seg=None, detalle=""):
    sesion = SesionTrabajo.objects.filter(usuario=usuario, fin__isnull=True).order_by("-inicio").first()
    return Evento.objects.create(
        usuario=usuario, sesion=sesion, accion=accion, empresa=empresa, documento=documento,
        cantidad=cantidad, duracion_seg=duracion_seg, detalle=detalle[:250],
    )
