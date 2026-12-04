"""
Núcleo contable: libro diario único de la empresa.

Todos los módulos (causación, POS, nómina, producción) y los comprobantes manuales se registran aquí
con comprobante y consecutivo. Lo registrado no se edita ni se borra: se anula con un comprobante de
reverso. Un mes cerrado no admite movimientos.
"""
from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords


class Clase(models.TextChoices):
    MANUAL = "MAN", "Comprobante contable"
    CAUSACION = "CAU", "Causación de compras"
    POS = "POS", "Venta POS"
    NOMINA = "NOM", "Nómina"
    PRODUCCION = "PRO", "Producción e inventario"
    SALDOS_INICIALES = "INI", "Saldos iniciales"
    ANULACION = "ANU", "Anulación (reverso)"
    CIERRE = "CIE", "Cierre del ejercicio"


class Periodo(models.Model):
    """Mes contable. Sin registro = abierto."""

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="periodos_contables")
    anio = models.PositiveSmallIntegerField()
    mes = models.PositiveSmallIntegerField()
    cerrado = models.BooleanField(default=False)
    cerrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    fecha_cierre = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("empresa", "anio", "mes")]
        ordering = ["empresa", "-anio", "-mes"]

    def __str__(self):
        return f"{self.mes:02d}/{self.anio} {'cerrado' if self.cerrado else 'abierto'}"


class Consecutivo(models.Model):
    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="+")
    clase = models.CharField(max_length=3, choices=Clase.choices)
    ultimo = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [("empresa", "clase")]


class Comprobante(models.Model):
    class Estado(models.TextChoices):
        CONTABILIZADO = "CON", "Contabilizado"
        ANULADO = "ANU", "Anulado"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.PROTECT, related_name="comprobantes_contables")
    clase = models.CharField(max_length=3, choices=Clase.choices)
    numero = models.PositiveIntegerField()
    fecha = models.DateField()
    descripcion = models.CharField(max_length=300)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.CONTABILIZADO)
    # De dónde viene (para no contabilizar dos veces lo mismo y para ir al documento de origen)
    origen = models.CharField(max_length=60, blank=True, help_text="Ej. pos.venta:15, nomina.periodo:3")
    anula = models.OneToOneField("self", on_delete=models.PROTECT, null=True, blank=True, related_name="anulado_por")
    motivo_anulacion = models.CharField(max_length=300, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    history = HistoricalRecords()

    class Meta:
        ordering = ["empresa", "-fecha", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["empresa", "clase", "numero"], name="comprobante_consecutivo_unico"),
            models.UniqueConstraint(fields=["empresa", "origen"], condition=~models.Q(origen="") & models.Q(estado="CON"),
                                    name="origen_contabilizado_una_vez"),
        ]

    def __str__(self):
        return f"{self.clase}-{self.numero} {self.fecha:%d/%m/%Y}"


class Movimiento(models.Model):
    comprobante = models.ForeignKey(Comprobante, on_delete=models.CASCADE, related_name="movimientos")
    orden = models.PositiveSmallIntegerField(default=0)
    cuenta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, related_name="movimientos_contables")
    tercero = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    centro_costo = models.ForeignKey("empresas.Sede", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    descripcion = models.CharField(max_length=300, blank=True)
    debito = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    credito = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    # Cartera y proveedores: el documento que se cruza (factura, cuenta de cobro) y su vencimiento
    documento = models.CharField("Documento cruce", max_length=40, blank=True)
    vence = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["comprobante", "orden"]
        indexes = [models.Index(fields=["cuenta", "comprobante"]), models.Index(fields=["tercero", "documento"])]


class Pendiente(models.Model):
    """Lo que un módulo intentó contabilizar y no pudo (falta una cuenta, mes cerrado…). Se reintenta."""

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="pendientes_contables")
    origen = models.CharField(max_length=60)
    descripcion = models.CharField(max_length=300)
    error = models.TextField()
    creado = models.DateTimeField(auto_now_add=True)
    intentos = models.PositiveSmallIntegerField(default=1)

    class Meta:
        unique_together = [("empresa", "origen")]
        ordering = ["empresa", "creado"]
