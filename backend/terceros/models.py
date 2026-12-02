"""
Terceros globales (se comparten entre empresas) y reglas contables por empresa.
"""
from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords


class Tercero(models.Model):
    nit = models.CharField(max_length=15, unique=True)
    dv = models.CharField("DV", max_length=1, blank=True)
    nombre = models.CharField(max_length=250)
    # Responsabilidades fiscales del RUT/XML, ej. "O-13;O-15;R-99-PN"
    responsabilidades = models.CharField(max_length=100, blank=True)
    ciiu = models.CharField("CIIU", max_length=10, blank=True)
    municipio = models.CharField("Municipio (código DANE)", max_length=10, blank=True)
    declarante = models.BooleanField(
        "Declarante de renta", null=True, blank=True,
        help_text="Define la tarifa de retención. Vacío = se asume declarante y se avisa al contador.",
    )
    history = HistoricalRecords()

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.nit})"

    def tiene(self, codigo):
        return codigo in [r.strip() for r in self.responsabilidades.split(";")]


class ReglaTercero(models.Model):
    """Cómo se causa un proveedor en una empresa. La IA solo propone; el contador aprueba."""

    class Estado(models.TextChoices):
        PROPUESTA = "PROP", "Propuesta"
        APROBADA = "APRO", "Aprobada"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="reglas")
    tercero = models.ForeignKey(Tercero, on_delete=models.CASCADE, related_name="reglas")
    tipo_item = models.CharField("Tipo de ítem (opcional)", max_length=80, blank=True)
    cuenta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT)
    sede = models.ForeignKey("empresas.Sede", on_delete=models.PROTECT, null=True, blank=True)
    concepto_retencion = models.CharField(max_length=60, blank=True)
    mueve_inventario = models.BooleanField(default=False)
    estado = models.CharField(max_length=4, choices=Estado.choices, default=Estado.PROPUESTA)
    aprobada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    # Aprendizaje: se actualiza con cada factura aprobada o corregida
    veces_aprobada = models.PositiveIntegerField(default=0)
    veces_corregida = models.PositiveIntegerField(default=0)
    aprobaciones_seguidas = models.PositiveIntegerField(
        default=0, help_text="Aprobaciones sin corrección desde la última vez que se corrigió.",
    )
    automatica = models.BooleanField(
        default=False,
        help_text="Se volvió automática por aprobaciones seguidas. La próxima factura sale causada sin intervención.",
    )
    bloquear_automatica = models.BooleanField(
        "No volver automática", default=False, help_text="El contador puede impedir que esta regla se automatice.",
    )
    ultima_vez = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("empresa", "tercero", "tipo_item")]

    def __str__(self):
        return f"{self.tercero} → {self.cuenta} ({self.get_estado_display()})"


class ReglaItem(models.Model):
    """
    Aprendizaje por ítem: qué cuenta lleva un producto del catálogo en una empresa
    (ej. "cebolla" → 1405 en Wiki), venga del proveedor que venga. Sirve para
    proveedores nuevos y para facturas con ítems mezclados.
    """

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="reglas_item")
    producto = models.ForeignKey("inventario.ProductoMaestro", on_delete=models.CASCADE, related_name="reglas")
    cuenta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT)
    veces_aprobada = models.PositiveIntegerField(default=0)
    veces_corregida = models.PositiveIntegerField(default=0)
    aprobaciones_seguidas = models.PositiveIntegerField(default=0)
    ultima_vez = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("empresa", "producto")]
        verbose_name = "aprendizaje por ítem"
        verbose_name_plural = "aprendizaje por ítem"

    def __str__(self):
        return f"{self.producto} → {self.cuenta}"
