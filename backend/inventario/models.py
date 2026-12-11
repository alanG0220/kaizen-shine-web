"""
Catálogo maestro de productos e insumos (base del módulo de costos, fase 3).

Idea: los productos (cebolla, tomate, pechuga...) y sus grupos de inventario se
crean UNA sola vez en el catálogo maestro. Cada empresa solo ACTIVA los que usa y
les pone sus datos propios (código en SIIGO/World Office, unidad de compra, cuenta).

Niveles del catálogo:
- Global (organizacion = vacío): lo mantiene la plataforma Kaizen; lo ven todas las organizaciones.
- Propio de una organización: productos que una firma agrega para sus clientes.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models, transaction
from simple_history.models import HistoricalRecords


class UnidadMedida(models.Model):
    """
    Unidades con el código UN/ECE que usa la DIAN en el XML (KGM, GRM, LTR, 94...).
    Cada unidad sabe convertirse a la unidad base de su magnitud (gramo, mililitro o
    unidad); así una receta puede pedir gramos de un producto que se compra por kilo.
    """

    class Magnitud(models.TextChoices):
        MASA = "MAS", "Masa (gramos)"
        VOLUMEN = "VOL", "Volumen (mililitros)"
        UNIDAD = "UND", "Unidades"

    codigo = models.CharField(max_length=5, unique=True)
    nombre = models.CharField(max_length=60)
    magnitud = models.CharField(max_length=3, choices=Magnitud.choices, default=Magnitud.UNIDAD)
    factor_base = models.DecimalField(
        "Equivale a (unidad base)", max_digits=12, decimal_places=4, default=1,
        help_text="Cuántos gramos, mililitros o unidades tiene. Ej. kilo = 1000, libra = 500, botella = 750.",
    )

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
    prefijo = models.CharField(
        "Prefijo de códigos", max_length=5, blank=True,
        help_text="Los productos del grupo se codifican solos: prefijo + consecutivo (CAR001, CAR002…).",
    )
    ultimo_consecutivo = models.PositiveIntegerField(default=0, editable=False)
    digitos = models.PositiveSmallIntegerField("Dígitos del consecutivo", default=3)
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

    def clean(self):
        if self.prefijo:
            self.prefijo = self.prefijo.upper()
            choque = GrupoInventario.objects.filter(prefijo=self.prefijo).exclude(pk=self.pk).filter(
                models.Q(organizacion__isnull=True) | models.Q(organizacion=self.organizacion))
            if choque.exists():
                raise ValidationError({"prefijo": f"El prefijo {self.prefijo} ya es de «{choque.first()}»."})

    def siguiente_codigo(self):
        """Reserva el siguiente código del grupo. Los códigos nunca se reutilizan."""
        with transaction.atomic():
            g = GrupoInventario.objects.select_for_update().get(pk=self.pk)
            if not g.prefijo:
                raise ValidationError(f"El grupo «{g}» no tiene prefijo para generar códigos.")
            g.ultimo_consecutivo += 1
            g.save(update_fields=["ultimo_consecutivo"])
            self.ultimo_consecutivo = g.ultimo_consecutivo
            return f"{g.prefijo}{g.ultimo_consecutivo:0{g.digitos}d}"


class ProductoMaestro(models.Model):
    organizacion = models.ForeignKey(
        "empresas.Organizacion", on_delete=models.CASCADE, null=True, blank=True, related_name="productos",
        help_text="Vacío = catálogo global de Kaizen.",
    )
    codigo = models.CharField(
        max_length=20, blank=True,
        help_text="Se genera solo al crear el producto (prefijo del grupo + consecutivo) y no cambia después.",
    )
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

    def save(self, *args, **kwargs):
        if not self.codigo:
            self.codigo = self.grupo.siguiente_codigo()
        super().save(*args, **kwargs)


class ProductoEmpresa(models.Model):
    """Activación de un producto maestro en una empresa, con sus datos propios."""

    class Clase(models.TextChoices):
        MATERIA_PRIMA = "MP", "Materia prima (1405)"
        EN_PROCESO = "PP", "Producto en proceso (1410)"
        TERMINADO = "PT", "Producto terminado (1430)"
        REVENTA = "RV", "Mercancía para la venta (1435)"
        EMPAQUE = "EM", "Envases y empaques (1460)"

    CUENTA_POR_CLASE = {"MP": "1405", "PP": "1410", "PT": "1430", "RV": "1435", "EM": "1460"}

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="productos")
    producto = models.ForeignKey(ProductoMaestro, on_delete=models.PROTECT, related_name="activaciones")
    activo = models.BooleanField(default=True)
    clase = models.CharField(max_length=2, choices=Clase.choices, default=Clase.MATERIA_PRIMA,
                             help_text="Define la cuenta de inventario por defecto y su papel en producción.")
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
    costo_promedio = models.DecimalField(
        "Costo promedio por unidad de inventario", max_digits=16, decimal_places=4, default=0,
        help_text="Por la unidad del producto (ej. por kilo). Se actualiza con las compras causadas.",
    )
    costo_actualizado = models.DateField(null=True, blank=True)
    presentacion_compra = models.CharField("Presentación de compra", max_length=80, blank=True)
    proveedor_habitual = models.CharField(max_length=150, blank=True)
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


# ====================================================================== recetas
ALERGENOS = [
    ("CERDO", "Cerdo"), ("PIMENTON", "Pimentón"), ("AJO", "Ajo"), ("LACTEOS", "Lácteos"), ("HUEVO", "Huevo"),
    ("MARISCOS", "Mariscos"), ("FRUTOS_SECOS", "Frutos secos"), ("GLUTEN", "Gluten"), ("PESCADO", "Pescado"),
    ("SOYA", "Soya"),
]


class Receta(models.Model):
    """
    Ficha técnica de un plato o de una preparación (salsa, fondo, masa) que se usa en otras recetas.
    Basada en el FORMATO DE RECETAS 2.0 de Kaizen, con estas mejoras:
    - Conversión de unidades: la cantidad se registra en la unidad de la cocina (g, ml, und) y se
      costea contra el costo del producto en su unidad de compra (kilo, litro, botella).
    - Subrecetas: una preparación se usa como ingrediente con su costo real.
    - Costo vivo: toma el costo promedio de la empresa, que se actualiza con las compras causadas.
    - % de costo sobre el precio de carta SIN impoconsumo.
    """

    class Tipo(models.TextChoices):
        PLATO = "PLA", "Plato de carta"
        PREPARACION = "PRE", "Preparación (subreceta)"

    class Estado(models.TextChoices):
        BORRADOR = "BOR", "Borrador"
        APROBADA = "APR", "Aprobada"
        INACTIVA = "INA", "Inactiva"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="recetas")
    codigo = models.CharField(max_length=20, blank=True, help_text="Se genera solo: REC0001, REC0002…")
    tipo = models.CharField(max_length=3, choices=Tipo.choices, default=Tipo.PLATO)
    nombre = models.CharField("Nombre del plato", max_length=150)
    descripcion = models.TextField(blank=True)
    descripcion_ingles = models.TextField("Descripción en inglés", blank=True)
    descripcion_otro_idioma = models.TextField("Descripción en el idioma del restaurante", blank=True)
    sede = models.ForeignKey("empresas.Sede", on_delete=models.SET_NULL, null=True, blank=True,
                             help_text="Centro de costo. Vacío = todos los puntos de venta.")
    domiciliable = models.BooleanField(default=False)
    vegetariano = models.BooleanField(default=False)
    vegano = models.BooleanField(default=False)
    alergenos = models.CharField(max_length=200, blank=True, help_text="Separados por coma: " +
                                 ", ".join(c for c, _ in ALERGENOS))
    porciones = models.DecimalField(max_digits=8, decimal_places=2, default=1)
    rinde_cantidad = models.DecimalField("Rinde (preparaciones)", max_digits=12, decimal_places=3, null=True, blank=True,
                                         help_text="Ej. la salsa BBQ rinde 2 kg.")
    rinde_unidad = models.ForeignKey(UnidadMedida, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    producto_resultado = models.ForeignKey(
        ProductoEmpresa, on_delete=models.PROTECT, null=True, blank=True, related_name="recetas_que_lo_producen",
        help_text="Si se produce por adelantado (salsa, masa, lasaña en porciones): el producto en proceso o "
                  "terminado que entra al inventario. Al venderlo se descuenta ese producto, no sus ingredientes.")
    porcentaje_adicionales = models.DecimalField("% adicionales", max_digits=5, decimal_places=2, default=Decimal("6"))
    porcentaje_cif = models.DecimalField("% CIF", max_digits=5, decimal_places=2, default=Decimal("35"))
    factor_margen = models.DecimalField("Factor de margen", max_digits=6, decimal_places=2, default=Decimal("4.32"),
                                        help_text="Precio sugerido = costo total × factor.")
    precio_carta = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    precio_incluye_impoconsumo = models.BooleanField(default=True)
    tarifa_impoconsumo = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("8"))
    procedimiento = models.TextField(blank=True)
    imagen = models.ImageField(upload_to="recetas/", null=True, blank=True)
    fecha_solicitud = models.DateField(null=True, blank=True)
    fecha_entrega = models.DateField(null=True, blank=True)
    desarrollado_por = models.CharField(max_length=120, blank=True)
    aprobado_por = models.CharField(max_length=120, blank=True)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.BORRADOR)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("empresa", "codigo")]
        ordering = ["empresa", "codigo"]

    def __str__(self):
        return f"{self.codigo} {self.nombre}"

    def clean(self):
        if self.estado == self.Estado.APROBADA and not self.aprobado_por:
            raise ValidationError({"aprobado_por": "Una receta aprobada debe decir quién la aprobó."})
        if self.tipo == self.Tipo.PREPARACION and not (self.rinde_cantidad and self.rinde_unidad_id):
            raise ValidationError({"rinde_cantidad": "Una preparación debe decir cuánto rinde para costearla como ingrediente."})

    def save(self, *args, **kwargs):
        if not self.codigo:
            from empresas.models import Empresa

            with transaction.atomic():
                Empresa.objects.select_for_update().get(pk=self.empresa_id)
                n = 0
                for c in Receta.objects.filter(empresa_id=self.empresa_id, codigo__startswith="REC").values_list("codigo", flat=True):
                    if c[3:].isdigit():
                        n = max(n, int(c[3:]))
                self.codigo = f"REC{n + 1:04d}"
                super().save(*args, **kwargs)
            return
        super().save(*args, **kwargs)


class IngredienteReceta(models.Model):
    receta = models.ForeignKey(Receta, on_delete=models.CASCADE, related_name="ingredientes")
    producto = models.ForeignKey(ProductoEmpresa, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    subreceta = models.ForeignKey(Receta, on_delete=models.PROTECT, null=True, blank=True, related_name="usada_en")
    unidad = models.ForeignKey(UnidadMedida, on_delete=models.PROTECT, related_name="+")
    cantidad_bruta = models.DecimalField("Peso bruto", max_digits=12, decimal_places=3)
    cantidad_neta = models.DecimalField("Peso neto", max_digits=12, decimal_places=3, null=True, blank=True,
                                        help_text="Después de limpiar o porcionar. Vacío = igual al bruto.")
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["receta", "orden", "id"]

    def __str__(self):
        return f"{self.receta.codigo}: {self.producto or self.subreceta}"

    def clean(self):
        if bool(self.producto_id) == bool(self.subreceta_id):
            raise ValidationError("Cada ingrediente es un producto o una subreceta (uno de los dos).")
        if self.subreceta_id and self.subreceta_id == self.receta_id:
            raise ValidationError("Una receta no puede usarse a sí misma.")
        if self.producto_id and self.producto.empresa_id != self.receta.empresa_id:
            raise ValidationError("El producto debe estar activo en la misma empresa de la receta.")
        if self.cantidad_neta is not None and self.cantidad_neta > self.cantidad_bruta:
            raise ValidationError({"cantidad_neta": "El peso neto no puede ser mayor que el bruto."})


# ====================================================================== movimientos y producción
class MovimientoInventario(models.Model):
    """Kárdex: cada entrada o salida, con su costo. Las existencias y el costo promedio salen de aquí."""

    class Origen(models.TextChoices):
        COMPRA = "COM", "Compra"
        VENTA = "VEN", "Venta"
        CONSUMO_PRODUCCION = "CPR", "Consumo en producción"
        ENTRADA_PRODUCCION = "EPR", "Entrada de producción"
        ENSAMBLE = "ENS", "Ensamble"
        TRASLADO = "TRA", "Traslado"
        AJUSTE = "AJU", "Ajuste por conteo"
        BAJA = "BAJ", "Baja y merma"
        INICIAL = "INI", "Saldo inicial"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="movimientos_inventario")
    bodega = models.ForeignKey("empresas.Bodega", on_delete=models.PROTECT, null=True, blank=True)
    producto = models.ForeignKey(ProductoEmpresa, on_delete=models.PROTECT, related_name="movimientos")
    fecha = models.DateTimeField(auto_now_add=True)
    origen = models.CharField(max_length=3, choices=Origen.choices)
    cantidad = models.DecimalField("Cantidad (+ entra, − sale)", max_digits=14, decimal_places=4)
    costo_unitario = models.DecimalField(max_digits=16, decimal_places=4)
    costo_total = models.DecimalField(max_digits=16, decimal_places=2)
    referencia = models.CharField(max_length=60, blank=True, help_text="Ej. OP0003, POS125, FE1021.")

    class Meta:
        ordering = ["fecha", "id"]


class OrdenProduccion(models.Model):
    """
    PRODUCCIÓN: materias primas → inventario en proceso (al iniciar) → producto terminado (al terminar,
    con la cantidad real: la merma sube el costo unitario).
    ENSAMBLE: componentes ya terminados y empaques → producto para la venta, en un solo paso (ej. combos).
    """

    class Tipo(models.TextChoices):
        PRODUCCION = "PRO", "Producción por receta"
        ENSAMBLE = "ENS", "Ensamble"

    class Estado(models.TextChoices):
        PLANEADA = "PLA", "Planeada"
        EN_PROCESO = "PRO", "En proceso"
        TERMINADA = "TER", "Terminada"
        ANULADA = "ANU", "Anulada"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="ordenes_produccion")
    numero = models.CharField(max_length=20, blank=True)
    tipo = models.CharField(max_length=3, choices=Tipo.choices, default=Tipo.PRODUCCION)
    receta = models.ForeignKey(Receta, on_delete=models.PROTECT, null=True, blank=True)
    producto_resultado = models.ForeignKey(ProductoEmpresa, on_delete=models.PROTECT, related_name="+")
    bodega = models.ForeignKey("empresas.Bodega", on_delete=models.PROTECT, null=True, blank=True)
    cantidad_planeada = models.DecimalField(max_digits=14, decimal_places=4, help_text="En la unidad del producto resultado.")
    cantidad_real = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    costo_estandar = models.DecimalField("Costo con la receta estándar", max_digits=16, decimal_places=2, default=0)
    costo_total = models.DecimalField("Costo real", max_digits=16, decimal_places=2, default=0)
    costo_unitario = models.DecimalField(max_digits=16, decimal_places=4, default=0)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.PLANEADA)
    iniciada = models.DateTimeField(null=True, blank=True)
    terminada = models.DateTimeField(null=True, blank=True)
    creada_por = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    notas = models.CharField(max_length=250, blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["-id"]
        unique_together = [("empresa", "numero")]
        verbose_name = "orden de producción o ensamble"
        verbose_name_plural = "órdenes de producción y ensambles"

    def __str__(self):
        return f"{self.numero} {self.producto_resultado.producto.nombre}"

    @property
    def merma_pct(self):
        if not self.cantidad_real or not self.cantidad_planeada:
            return None
        return ((1 - self.cantidad_real / self.cantidad_planeada) * 100).quantize(Decimal("0.01"))


class ComponenteOrden(models.Model):
    """
    La orden nace con la receta estándar (cantidad_estandar). Al ejecutarla se registra lo realmente
    usado (cantidad), que puede cambiar por el rendimiento de la materia prima; la diferencia queda medida.
    """

    orden = models.ForeignKey(OrdenProduccion, on_delete=models.CASCADE, related_name="componentes")
    producto = models.ForeignKey(ProductoEmpresa, on_delete=models.PROTECT, related_name="+")
    cantidad_estandar = models.DecimalField("Según la receta estándar", max_digits=14, decimal_places=4, default=0)
    cantidad = models.DecimalField("Realmente usada", max_digits=14, decimal_places=4)
    costo_estandar = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    costo = models.DecimalField("Costo real", max_digits=16, decimal_places=2, default=0)

    @property
    def desviacion_pct(self):
        if not self.cantidad_estandar:
            return None
        return ((self.cantidad / self.cantidad_estandar - 1) * 100).quantize(Decimal("0.01"))


class AsientoInventario(models.Model):
    """Asiento contable de producción y ensambles (va a Contabilidad)."""

    orden = models.ForeignKey(OrdenProduccion, on_delete=models.CASCADE, related_name="asiento")
    etapa = models.CharField(max_length=20, help_text="inicio, terminación o ensamble")
    cuenta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True)
    descripcion = models.CharField(max_length=200)
    debito = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    credito = models.DecimalField(max_digits=16, decimal_places=2, default=0)


class TomaFisica(models.Model):
    """
    Conteo físico del inventario. Al crearla se congela la existencia teórica del kárdex; el conteo es ciego
    (quien cuenta no ve el teórico). Al aplicarla, las diferencias se ajustan en el kárdex al costo promedio
    y se contabilizan: faltantes al gasto, sobrantes al ingreso.
    """

    class Estado(models.TextChoices):
        CONTEO = "CON", "En conteo"
        APLICADA = "APL", "Aplicada"
        ANULADA = "ANU", "Anulada"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="tomas_fisicas")
    numero = models.CharField(max_length=20)
    bodega = models.ForeignKey("empresas.Bodega", on_delete=models.PROTECT, null=True, blank=True)
    alcance = models.CharField(max_length=120, blank=True, help_text="Ej. Todo · Grupo Licores · Clase A")
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.CONTEO)
    creada = models.DateTimeField(auto_now_add=True)
    creada_por = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    aplicada = models.DateTimeField(null=True, blank=True)
    aplicada_por = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cuenta_faltante = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    cuenta_sobrante = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    notas = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-creada"]
        constraints = [models.UniqueConstraint(fields=["empresa", "numero"], name="toma_numero_unico")]

    def __str__(self):
        return self.numero


class LineaToma(models.Model):
    toma = models.ForeignKey(TomaFisica, on_delete=models.CASCADE, related_name="lineas")
    producto = models.ForeignKey(ProductoEmpresa, on_delete=models.PROTECT, related_name="+")
    teorico = models.DecimalField("Existencia según kárdex al congelar", max_digits=14, decimal_places=4)
    costo_unitario = models.DecimalField("Costo promedio al congelar", max_digits=16, decimal_places=4)
    contado = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    contado_por = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    observacion = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["producto__producto__grupo__nombre", "producto__producto__nombre"]
        constraints = [models.UniqueConstraint(fields=["toma", "producto"], name="toma_producto_unico")]

    @property
    def diferencia(self):
        return None if self.contado is None else self.contado - self.teorico
