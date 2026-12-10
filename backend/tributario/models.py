"""
Tablas de tarifas tributarias por VIGENCIA (rango de fechas), no por año.

Por qué: en 2026 la retención en la fuente cambió tres veces (Decreto 572 de 2025,
su suspensión el 8 de mayo y su restablecimiento el 1 de julio) y el ICA de Bogotá
cambió con el Acuerdo 1084 de 2026 en fechas distintas por actividad.

Reglas:
- Ningún valor tributario está escrito en el código: todo vive en estas tablas y se
  edita en el administrador.
- Cada tabla dice qué norma la soporta y desde/hasta cuándo rige.
- Cada factura se calcula con la tabla vigente en SU fecha (las facturas viejas
  conservan sus tarifas).
- Solo las tablas VALIDADAS (por un contador o administrador) se usan en producción.
  Las de borrador sirven para preparar la siguiente vigencia.
- "Nueva versión" copia una tabla completa para el siguiente cambio normativo.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from simple_history.models import HistoricalRecords


class Municipio(models.Model):
    codigo_dane = models.CharField("Código DANE", max_length=5, unique=True)
    nombre = models.CharField(max_length=100)
    departamento = models.CharField(max_length=100)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.departamento})"


class TablaTarifas(models.Model):
    class Alcance(models.TextChoices):
        NACIONAL = "NAL", "Nacional (DIAN: UVT, retención en la fuente, ReteIVA)"
        MUNICIPAL = "MUN", "Municipal (ICA y ReteICA de una ciudad)"

    class Estado(models.TextChoices):
        BORRADOR = "BOR", "Borrador (no se usa)"
        VALIDADA = "VAL", "Validada (en uso)"

    nombre = models.CharField(max_length=150, help_text="Ej. 'Retención 2026 – Decreto 572 restablecido'")
    alcance = models.CharField(max_length=3, choices=Alcance.choices)
    municipio = models.ForeignKey(Municipio, on_delete=models.PROTECT, null=True, blank=True, related_name="tablas")
    vigente_desde = models.DateField()
    vigente_hasta = models.DateField(null=True, blank=True, help_text="Vacío = vigente hasta nuevo cambio.")
    norma = models.CharField("Norma que la soporta", max_length=300,
                             help_text="Ej. 'Resolución DIAN 000238 de 2025; Decreto 0572 de 2025'")
    # Nacional
    uvt = models.DecimalField("Valor UVT", max_digits=10, decimal_places=0, null=True, blank=True)
    reteiva_porcentaje = models.DecimalField("ReteIVA (% del IVA)", max_digits=5, decimal_places=2, null=True, blank=True)
    cuenta_reteiva = models.CharField("Cuenta PUC de ReteIVA", max_length=8, blank=True, default="2367",
                                      help_text="Cuenta (o grupo) del PUC donde debe quedar el ReteIVA. Predeterminada.")
    cuenta_reteica = models.CharField("Cuenta PUC de ReteICA", max_length=8, blank=True, default="2368",
                                      help_text="Cuenta (o grupo) del PUC donde debe quedar el ReteICA. Predeterminada.")
    # Municipal (ReteICA)
    reteica_base_compras_uvt = models.DecimalField("ReteICA: base mínima compras (UVT)", max_digits=8, decimal_places=2, null=True, blank=True)
    reteica_base_servicios_uvt = models.DecimalField("ReteICA: base mínima servicios (UVT)", max_digits=8, decimal_places=2, null=True, blank=True)
    reteica_excluye_regimen_simple = models.BooleanField(
        "No retener ICA a régimen simple", default=True,
        help_text="Según el acuerdo municipal. En Bogotá los contribuyentes del SIMPLE no son sujetos de ReteICA.",
    )
    tarifa_residual_comercio = models.DecimalField("Tarifa residual comercio/industria (por mil)", max_digits=6, decimal_places=3, null=True, blank=True)
    tarifa_residual_servicios = models.DecimalField("Tarifa residual servicios (por mil)", max_digits=6, decimal_places=3, null=True, blank=True)

    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.BORRADOR)
    validada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    validada_en = models.DateTimeField(null=True, blank=True)
    notas = models.TextField(blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["alcance", "municipio__nombre", "-vigente_desde"]
        verbose_name = "tabla de tarifas"
        verbose_name_plural = "tablas de tarifas"

    def __str__(self):
        hasta = self.vigente_hasta or "…"
        donde = f" {self.municipio.nombre}" if self.municipio else ""
        return f"{self.get_alcance_display().split(' ')[0]}{donde} {self.vigente_desde}→{hasta} [{self.get_estado_display().split(' ')[0]}]"

    def clean(self):
        if self.vigente_hasta and self.vigente_hasta < self.vigente_desde:
            raise ValidationError("La fecha final es anterior a la inicial.")
        if self.alcance == self.Alcance.MUNICIPAL and not self.municipio_id:
            raise ValidationError("Una tabla municipal necesita el municipio.")
        if self.alcance == self.Alcance.NACIONAL and (self.municipio_id or not self.uvt):
            raise ValidationError("Una tabla nacional no lleva municipio y sí lleva el valor de la UVT.")
        if self.estado == self.Estado.VALIDADA:
            choque = TablaTarifas.objects.filter(
                alcance=self.alcance, municipio_id=self.municipio_id, estado=self.Estado.VALIDADA,
            ).exclude(pk=self.pk).filter(
                Q(vigente_hasta__isnull=True) | Q(vigente_hasta__gte=self.vigente_desde),
            )
            if self.vigente_hasta:
                choque = choque.filter(vigente_desde__lte=self.vigente_hasta)
            if choque.exists():
                raise ValidationError(
                    f"Se cruza con otra tabla validada ({choque.first()}). Cierre primero su fecha 'hasta'."
                )

    def pesos(self, uvt_base, uvt=None):
        """Convierte una base en UVT a pesos con la UVT de la tabla (o la indicada)."""
        valor_uvt = uvt or self.uvt
        return (Decimal(uvt_base) * Decimal(valor_uvt)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


class ConceptoRetencion(models.Model):
    class Tipo(models.TextChoices):
        COMPRA = "COM", "Compras"
        SERVICIO = "SER", "Servicios"
        HONORARIO = "HON", "Honorarios y comisiones"
        ARRENDAMIENTO = "ARR", "Arrendamientos"
        TRANSPORTE = "TRA", "Transporte"
        OTRO = "OTR", "Otro"

    tabla = models.ForeignKey(TablaTarifas, on_delete=models.CASCADE, related_name="conceptos")
    codigo = models.CharField(max_length=30, help_text="Código interno estable entre vigencias, ej. COMPRAS_GENERALES")
    nombre = models.CharField(max_length=150)
    tipo = models.CharField(max_length=3, choices=Tipo.choices)
    base_minima_uvt = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    tarifa_declarante = models.DecimalField("Tarifa declarante (%)", max_digits=5, decimal_places=2)
    tarifa_no_declarante = models.DecimalField("Tarifa no declarante (%)", max_digits=5, decimal_places=2)
    cuenta_puc = models.CharField("Cuenta PUC", max_length=8, default="2365",
                                  help_text="Subcuenta del PUC (Decreto 2650/93) donde debe quedar esta retención, ej. 236540 compras.")
    nota = models.CharField(max_length=250, blank=True)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("tabla", "codigo")]
        ordering = ["tabla", "tipo", "nombre"]
        verbose_name = "concepto de retención"
        verbose_name_plural = "conceptos de retención"

    def __str__(self):
        return f"{self.nombre} ({self.tarifa_declarante}% / {self.tarifa_no_declarante}%, base {self.base_minima_uvt} UVT)"


class TarifaICA(models.Model):
    """Tarifa de ICA de una actividad en un municipio (se usa para la ReteICA)."""

    class Tipo(models.TextChoices):
        INDUSTRIAL = "IND", "Industrial"
        COMERCIAL = "COM", "Comercial"
        SERVICIOS = "SER", "Servicios"
        FINANCIERA = "FIN", "Financiera"

    tabla = models.ForeignKey(TablaTarifas, on_delete=models.CASCADE, related_name="tarifas_ica")
    codigo_actividad = models.CharField("Código CIIU o municipal", max_length=10)
    descripcion = models.CharField(max_length=250)
    tipo = models.CharField(max_length=3, choices=Tipo.choices)
    tarifa_por_mil = models.DecimalField(max_digits=6, decimal_places=3)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("tabla", "codigo_actividad")]
        ordering = ["tabla", "codigo_actividad"]
        verbose_name = "tarifa ICA"
        verbose_name_plural = "tarifas ICA"

    def __str__(self):
        return f"{self.codigo_actividad} {self.descripcion} ({self.tarifa_por_mil}‰)"


class TarifaImpuesto(models.Model):
    """Tarifas de IVA e impoconsumo que se pueden facturar en la vigencia de la tabla nacional.

    Así la factura no trae los porcentajes escritos en el código: cuando una reforma cambia una tarifa se crea la
    nueva versión de la tabla con su fecha y, al validarla, las facturas desde esa fecha usan las nuevas.
    """

    class Impuesto(models.TextChoices):
        IVA = "IVA", "IVA"
        INC = "INC", "Impuesto nacional al consumo"

    tabla = models.ForeignKey(TablaTarifas, on_delete=models.CASCADE, related_name="tarifas_impuesto")
    impuesto = models.CharField(max_length=3, choices=Impuesto.choices)
    tarifa = models.DecimalField("Tarifa (%)", max_digits=5, decimal_places=2)
    nombre = models.CharField(max_length=120, help_text="Ej. «General», «Restaurantes y bares», «Exento».")
    norma = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["impuesto", "tarifa"]
        constraints = [models.UniqueConstraint(fields=["tabla", "impuesto", "tarifa"], name="tarifa_impuesto_unica")]

    def __str__(self):
        return f"{self.impuesto} {self.tarifa}% {self.nombre}"


class NovedadNormativa(models.Model):
    """Reformas, decretos o fallos que pueden cambiar tarifas: se siguen hasta que se reflejan en las tablas."""

    class Estado(models.TextChoices):
        PROYECTO = "PRO", "Proyecto en trámite"
        APROBADA = "APR", "Aprobada, pendiente de entrar en vigencia"
        VIGENTE = "VIG", "Vigente"
        DESCARTADA = "DES", "Archivada, caída o suspendida"

    titulo = models.CharField(max_length=200)
    norma = models.CharField("Norma o proyecto", max_length=200)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.PROYECTO)
    impuestos = models.CharField("Impuestos que afecta", max_length=200, help_text="IVA, INC, retención, ICA…")
    vigencia_desde = models.DateField("Desde cuándo aplicaría", null=True, blank=True)
    resumen = models.TextField(blank=True)
    enlace = models.URLField(blank=True)
    tablas_actualizadas = models.BooleanField(
        default=False, help_text="Marcar cuando las tablas de tarifas ya reflejan el cambio (apaga la alarma).")
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["tablas_actualizadas", "vigencia_desde"]
        verbose_name = "novedad normativa"
        verbose_name_plural = "novedades normativas"

    def __str__(self):
        return self.titulo
