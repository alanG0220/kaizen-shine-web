"""
Catálogo maestro de productos e insumos (base del módulo de costos, fase 3).

Idea: los productos (cebolla, tomate, pechuga...) y sus grupos de inventario se
crean UNA sola vez en el catálogo maestro. Cada empresa solo ACTIVA los que usa y
les pone sus datos propios (código en SIIGO/World Office, unidad de compra, cuenta).

Niveles del catálogo:
- Global (organizacion = vacío): lo mantiene la plataforma Kaizen; lo ven todas las organizaciones.
- Propio de una organización: productos que una firma agrega para sus clientes.
"""
from django.db import models
from simple_history.models import HistoricalRecords


class UnidadMedida(models.Model):
    """Unidades con el código UN/ECE que usa la DIAN en el XML (KGM, GRM, LTR, UNI/NIU...)."""

    codigo = models.CharField(max_length=5, unique=True)
    nombre = models.CharField(max_length=60)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "unidad de medida"
        verbose_name_plural = "unidades de medida"

    def __str__(self):
        return f"{self.nombre} ({self.codigo})"


class GrupoInventario(models.Model):
    organizacion = models.ForeignKey(
        "empresas.Organizacion", on_delete=models.CASCADE, null=True, blank=True, related_name="grupos",
        help_text="Vacío = catálogo global de Kaizen.",
    )
    codigo = models.CharField(max_length=10)
    nombre = models.CharField(max_length=100)
    padre = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="subgrupos")
    es_materia_prima = models.BooleanField(
        default=True, help_text="Entra en la base de costo de venta (ASEO y EMPAQUES no).",
    )
    cuenta_inventario_sugerida = models.CharField("Cuenta PUC inventario sugerida", max_length=12, blank=True)
    cuenta_costo_sugerida = models.CharField("Cuenta PUC costo sugerida", max_length=12, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)
    history = HistoricalRecords()

    class Meta:
        ordering = ["orden", "nombre"]
        unique_together = [("organizacion", "codigo")]
        verbose_name = "grupo de inventario"
        verbose_name_plural = "grupos de inventario"

    def __str__(self):
        return self.nombre


class ProductoMaestro(models.Model):
    organizacion = models.ForeignKey(
        "empresas.Organizacion", on_delete=models.CASCADE, null=True, blank=True, related_name="productos",
        help_text="Vacío = catálogo global de Kaizen.",
    )
    codigo = models.CharField(max_length=20)
    nombre = models.CharField(max_length=150)
    grupo = models.ForeignKey(GrupoInventario, on_delete=models.PROTECT, related_name="productos")
    unidad = models.ForeignKey(UnidadMedida, on_delete=models.PROTECT)
    tarifa_iva = models.DecimalField("IVA habitual %", max_digits=5, decimal_places=2, default=0)
    sinonimos = models.TextField(
        blank=True,
        help_text="Cómo aparece en las facturas de los proveedores, uno por línea "
                  "(ej. CEBOLLA CABEZONA BLANCA, CEB. CABEZONA). Sirve para reconocer el ítem del XML.",
    )
    activo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["grupo__orden", "nombre"]
        unique_together = [("organizacion", "codigo")]
        verbose_name = "producto maestro"
        verbose_name_plural = "catálogo maestro de productos"

    def __str__(self):
        return f"{self.codigo} {self.nombre}"


class ProductoEmpresa(models.Model):
    """Activación de un producto maestro en una empresa, con sus datos propios."""

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="productos")
    producto = models.ForeignKey(ProductoMaestro, on_delete=models.PROTECT, related_name="activaciones")
    activo = models.BooleanField(default=True)
    codigo_programa = models.CharField("Código en SIIGO / World Office", max_length=30, blank=True)
    id_externo = models.CharField("ID en SIIGO / World Office", max_length=60, blank=True)
    unidad_compra = models.ForeignKey(
        UnidadMedida, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        help_text="Si se compra distinto a como se inventaría (ej. bulto de 50 kg).",
    )
    factor_conversion = models.DecimalField(
        "Unidades de inventario por unidad de compra", max_digits=12, decimal_places=4, default=1,
    )
    cuenta_inventario = models.ForeignKey(
        "empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
    )
    cuenta_costo = models.ForeignKey(
        "empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
    )
    history = HistoricalRecords()

    class Meta:
        unique_together = [("empresa", "producto")]
        verbose_name = "producto activo en empresa"
        verbose_name_plural = "productos activos por empresa"

    def __str__(self):
        return f"{self.producto} @ {self.empresa}"


def catalogo_visible(organizacion):
    """Productos que una organización puede activar: los globales + los propios."""
    q = models.Q(organizacion__isnull=True)
    if organizacion is not None:
        q |= models.Q(organizacion=organizacion)
    return ProductoMaestro.objects.filter(q, activo=True)
