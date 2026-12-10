"""
Cobro de la mensualidad de Kaizen, por módulo contratado (solo POS, solo contabilidad o todo).

El cliente paga con la llave Bre-B (o el QR) de Kaizen BG: el dinero llega directo a su cuenta, sin pasarela.
Cada cobro lleva unos pesos de diferencia (valor único) para que la conciliación bancaria sepa quién pagó.
"""
from django.conf import settings
from django.db import models


class PrecioModulo(models.Model):
    """Precio mensual por empresa de cada módulo. Se define cuando Kaizen esté listo (en cero no se cobra)."""

    modulo = models.CharField(max_length=6, unique=True)
    valor_mensual = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    actualizado = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.modulo}: {self.valor_mensual}"


class ConfiguracionCobro(models.Model):
    """Una sola fila: cómo se cobra y dónde llega el dinero."""

    llave_breb = models.CharField("Llave Bre-B de Kaizen BG", max_length=80, blank=True)
    titular = models.CharField(max_length=150, default="KAIZEN BG S.A.S.")
    banco = models.CharField(max_length=80, blank=True)
    qr = models.TextField("Imagen del QR (data URL)", blank=True, help_text="El QR de negocio que entrega el banco")
    dia_corte = models.PositiveSmallIntegerField("Día en que se genera el cobro", default=1)
    dias_plazo = models.PositiveSmallIntegerField("Días para pagar", default=5)
    empresa_kaizen = models.ForeignKey("empresas.Empresa", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                       help_text="La empresa Kaizen BG en la plataforma (su contabilidad recibe los pagos)")
    cuenta_bancos = models.ForeignKey("empresas.CuentaPUC", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                      help_text="Cuenta de bancos de Kaizen BG donde llegan los pagos (se cruza en la conciliación)")
    exentas = models.ManyToManyField("empresas.Organizacion", blank=True, related_name="+",
                                     help_text="Organizaciones a las que no se les cobra (Kaizen BG, pruebas, cortesías)")

    @classmethod
    def actual(cls):
        return cls.objects.first() or cls.objects.create()


class Cobro(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = "PEN", "Pendiente de pago"
        REPORTADO = "REP", "Pago reportado por el cliente"
        PAGADO = "PAG", "Pagado"
        ANULADO = "ANU", "Anulado"

    organizacion = models.ForeignKey("empresas.Organizacion", on_delete=models.PROTECT, related_name="cobros")
    periodo = models.DateField(help_text="Primer día del mes que se cobra")
    detalle = models.JSONField(default=list, help_text="[{empresa, modulo, nombre, valor}]")
    valor_base = models.DecimalField(max_digits=14, decimal_places=0)
    ajuste = models.PositiveSmallIntegerField(default=0, help_text="Pesos de diferencia para identificar el pago")
    valor_total = models.DecimalField(max_digits=14, decimal_places=0)
    vence = models.DateField()
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.PENDIENTE)
    reporte_cliente = models.CharField(max_length=300, blank=True)
    pagado_en = models.DateField(null=True, blank=True)
    linea_extracto = models.OneToOneField("contabilidad.LineaExtracto", on_delete=models.SET_NULL, null=True, blank=True, related_name="cobro")
    nota = models.CharField(max_length=300, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-periodo", "organizacion__nombre"]
        constraints = [
            models.UniqueConstraint(fields=["organizacion", "periodo"], condition=~models.Q(estado="ANU"), name="un_cobro_por_mes"),
        ]

    def __str__(self):
        return f"{self.organizacion} {self.periodo:%Y-%m}: {self.valor_total}"
