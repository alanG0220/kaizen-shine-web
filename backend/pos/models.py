"""
Módulo POS (se vende solo o con los demás módulos).

Referencia: Siigo POS GastroBar (docs/pos-referencia.md), con las mejoras Kaizen:
- Precio de carta CON impoconsumo; la base, el INC, la propina y el recargo se calculan.
- Propina voluntaria solo en restaurantes: sugerida al 10 % sobre la base sin impuestos,
  modificable por % o valor, o sin propina. Va a una cuenta 28 (ingresos para terceros).
- Recargo de domicilio igual: % o valor configurable y modificable, a su propia cuenta.
- Selecciones por producto (ej. "Caja de sushi", "Bolsa de seguridad") que pueden o no cambiar
  el precio y que descuentan su inventario y suman su costo.
- Turno diario con arqueo ciego; alerta si un turno pasa de 24 horas abierto.
- Al cerrar la cuenta: documento electrónico a la DIAN, asiento contable y consumo de inventario
  por receta, sin exportar ni importar.
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from simple_history.models import HistoricalRecords

CERO = Decimal("0")


class Modo(models.TextChoices):
    PORCENTAJE = "PCT", "Porcentaje"
    VALOR = "VAL", "Valor"
    NINGUNO = "NO", "No aplica"


def _validar_cuenta_terceros(cuenta, campo):
    if cuenta is not None and not cuenta.codigo.startswith("28"):
        raise ValidationError({campo: "Debe ser una cuenta 28 (ingresos recibidos para terceros): no es ingreso del negocio."})


class Domicilio(models.TextChoices):
    PROPIO = "PRO", "Domiciliario propio (ingreso del negocio)"
    TERCERO = "TER", "Tercero: mensajero externo o plataforma (ingreso para terceros)"


class Plataforma(models.TextChoices):
    RAPPI = "RAP", "Rappi"
    DIDI = "DID", "DiDi Food"
    AGREGADOR = "AGR", "Agregador (varias plataformas en una sola conexión)"
    OTRA = "OTR", "Otra plataforma"


class PuntoVenta(models.Model):
    class Facturacion(models.TextChoices):
        POS = "POS", "Documento equivalente POS (restaurantes)"
        FACTURA = "FE", "Factura electrónica de venta (otros negocios)"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="puntos_venta")
    sede = models.ForeignKey("empresas.Sede", on_delete=models.PROTECT, related_name="puntos_venta")
    bodega = models.ForeignKey("empresas.Bodega", on_delete=models.PROTECT, null=True, blank=True,
                               help_text="Bodega de la que se descuenta el inventario de lo vendido.")
    nombre = models.CharField(max_length=100)
    tipo_comprobante = models.ForeignKey("empresas.TipoComprobante", on_delete=models.PROTECT, null=True, blank=True,
                                         help_text="Documento equivalente POS (DIAN 20) o factura electrónica (01).")
    facturacion = models.CharField(max_length=3, choices=Facturacion.choices, default=Facturacion.POS)
    maneja_inventario = models.BooleanField(
        default=True, help_text="Si no, la venta no descarga inventario ni registra costo (ej. servicios).")
    es_restaurante = models.BooleanField(default=True, help_text="Solo los restaurantes sugieren propina.")
    propina_sugerida = models.DecimalField("Propina sugerida (%)", max_digits=5, decimal_places=2, default=Decimal("10"))
    cuenta_propinas = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True,
                                        related_name="+", help_text="Cuenta 28: ingresos recibidos para terceros.")
    recargo_domicilio_modo = models.CharField(max_length=3, choices=Modo.choices, default=Modo.NINGUNO)
    recargo_domicilio = models.DecimalField("Recargo de domicilio (% o valor)", max_digits=12, decimal_places=2, default=0)
    domicilio_por_defecto = models.CharField(
        max_length=3, choices=Domicilio.choices, default=Domicilio.TERCERO,
        help_text="Los dos escenarios pueden darse en el mismo negocio: se elige en cada domicilio.")
    cuenta_recargo_domicilio = models.ForeignKey(
        "empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        verbose_name="Cuenta del recargo cuando lo presta un tercero", help_text="Cuenta 28 (ingresos para terceros).")
    cuenta_domicilio_propio = models.ForeignKey(
        "empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        verbose_name="Cuenta del recargo cuando lo presta el negocio", help_text="Cuenta de ingreso (clase 4).")
    cuenta_ingresos = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True,
                                        related_name="+", help_text="Ej. 4140 hoteles y restaurantes.")
    cuenta_inventario = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True,
                                          related_name="+", help_text="Si el producto no tiene la suya (ej. 1405).")
    cuenta_costo = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+", help_text="Si el producto no tiene la suya (ej. 6140).")
    resolucion = models.ForeignKey(
        "facturacion_electronica.ResolucionNumeracion", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        help_text="Resolución DIAN de la que sale el número. Se toma al cobrar, no al abrir la cuenta.")
    lista_mesa = models.ForeignKey("ListaPrecios", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                   verbose_name="Lista de precios en mesa y barra",
                                   help_text="Vacío: el precio de la carta.")
    lista_llevar = models.ForeignKey("ListaPrecios", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                     verbose_name="Lista de precios para llevar", help_text="Vacío: el precio de la carta.")
    lista_domicilio = models.ForeignKey("ListaPrecios", on_delete=models.PROTECT, null=True, blank=True,
                                        related_name="+", verbose_name="Lista de precios a domicilio",
                                        help_text="Vacío: el precio de la carta. Las plataformas traen su propio precio.")
    hora_apertura = models.TimeField(null=True, blank=True, help_text="Hora en que abre la caja cada día.")
    hora_cierre = models.TimeField(null=True, blank=True,
                                   help_text="Hora de cierre. Si es menor que la de apertura, cierra al día siguiente (ej. 2:00 a. m.).")
    activo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = "punto de venta"
        verbose_name_plural = "puntos de venta"

    def __str__(self):
        return f"{self.nombre} ({self.empresa})"

    def clean(self):
        _validar_cuenta_terceros(self.cuenta_propinas, "cuenta_propinas")
        _validar_cuenta_terceros(self.cuenta_recargo_domicilio, "cuenta_recargo_domicilio")
        if self.cuenta_domicilio_propio_id and not self.cuenta_domicilio_propio.codigo.startswith("4"):
            raise ValidationError({"cuenta_domicilio_propio": "El domicilio propio es ingreso del negocio: use una cuenta clase 4."})
        clase = "POS" if self.facturacion == self.Facturacion.POS else "FV"
        if self.tipo_comprobante_id and self.tipo_comprobante.clase != clase:
            raise ValidationError({"tipo_comprobante": f"Este punto factura con {self.get_facturacion_display()}: "
                                                       f"elija un tipo de comprobante de clase {clase}."})
        if self.sede_id and self.sede.empresa_id != self.empresa_id:
            raise ValidationError({"sede": "La sede debe ser de la misma empresa."})
        for campo in ("lista_mesa", "lista_llevar", "lista_domicilio"):
            lista = getattr(self, campo)
            if lista is not None and lista.empresa_id != self.empresa_id:
                raise ValidationError({campo: "La lista de precios debe ser de la misma empresa."})
        if self.resolucion_id:
            tipo = "20" if self.facturacion == self.Facturacion.POS else "01"
            if self.resolucion.emisor.empresa_id != self.empresa_id:
                raise ValidationError({"resolucion": "La resolución debe ser de la misma empresa."})
            if self.resolucion.tipo_documento != tipo:
                raise ValidationError({"resolucion": f"Este punto factura con {self.get_facturacion_display()}: "
                                                     "elija una resolución de ese tipo de documento."})


class Zona(models.Model):
    """Zonas del salón (Salón, Terraza, Segundo piso). Opcionales: un negocio pequeño no las necesita."""

    punto_venta = models.ForeignKey(PuntoVenta, on_delete=models.CASCADE, related_name="zonas")
    nombre = models.CharField(max_length=40)
    orden = models.PositiveSmallIntegerField(default=0)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ["orden", "nombre"]
        unique_together = [("punto_venta", "nombre")]

    def __str__(self):
        return self.nombre


class IntegracionDomicilios(models.Model):
    """
    Conexión de un punto de venta con una plataforma de domicilios (Rappi, DiDi Food, un agregador…)
    para descargar sus órdenes y facturarlas. Las credenciales NUNCA se guardan aquí: solo el nombre
    del secreto (variable de entorno del servidor) donde están.
    """

    punto_venta = models.ForeignKey(PuntoVenta, on_delete=models.CASCADE, related_name="plataformas")
    plataforma = models.CharField(max_length=3, choices=Plataforma.choices)
    id_tienda = models.CharField("ID de la tienda en la plataforma", max_length=80)
    secreto_credenciales = models.CharField(
        "Nombre del secreto con las credenciales", max_length=80, blank=True,
        help_text="Nombre de la variable de entorno en el servidor (ej. RAPPI_CACAO_CAJA1). Nunca la llave misma.")
    forma_pago = models.ForeignKey(
        "empresas.FormaPago", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        help_text="Cuenta por cobrar a la plataforma: las órdenes pagadas en la app se cobran ahí.")
    activa = models.BooleanField(default=True)
    ultima_sincronizacion = models.DateTimeField(null=True, blank=True, editable=False)
    history = HistoricalRecords()

    class Meta:
        verbose_name = "integración de domicilios"
        verbose_name_plural = "integraciones de domicilios"
        unique_together = [("punto_venta", "plataforma", "id_tienda")]

    def __str__(self):
        return f"{self.get_plataforma_display()} · {self.punto_venta.nombre}"

    def clean(self):
        if self.forma_pago_id and self.forma_pago.empresa_id != self.punto_venta.empresa_id:
            raise ValidationError({"forma_pago": "La forma de pago debe ser de la misma empresa."})


class Mesa(models.Model):
    """Mesas del salón. Se ocupan con la primera orden y quedan libres al pagar la cuenta."""

    punto_venta = models.ForeignKey(PuntoVenta, on_delete=models.CASCADE, related_name="mesas")
    zona = models.ForeignKey(Zona, on_delete=models.PROTECT, null=True, blank=True, related_name="mesas",
                             help_text="Opcional. Sin zonas, todas las mesas se ven juntas.")
    nombre = models.CharField(max_length=30)
    capacidad = models.PositiveSmallIntegerField(default=4)
    orden = models.PositiveSmallIntegerField(default=0)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ["zona__orden", "orden", "nombre"]
        unique_together = [("punto_venta", "nombre")]

    def __str__(self):
        return self.nombre

    def clean(self):
        if self.zona_id and self.zona.punto_venta_id != self.punto_venta_id:
            raise ValidationError({"zona": "La zona debe ser del mismo punto de venta."})


# ====================================================================== impresoras y carta
class Impresora(models.Model):
    """
    Impresoras del punto de venta. La de SALIDA imprime pre-cuentas y facturas en caja;
    las de COMANDA reciben solo los productos de sus categorías (bar, cocina fría, caliente…).
    El navegador no imprime directo en impresoras de red: un agente de impresión local
    toma la cola de comandas por la API y las imprime (ESC/POS).
    """

    class Uso(models.TextChoices):
        SALIDA = "SAL", "Salida (caja: pre-cuenta y factura)"
        COMANDA = "COM", "Comanda (zona de preparación)"

    class Conexion(models.TextChoices):
        RED = "RED", "Red (IP)"
        USB = "USB", "USB en el equipo de caja"

    punto_venta = models.ForeignKey(PuntoVenta, on_delete=models.CASCADE, related_name="impresoras")
    nombre = models.CharField(max_length=60, help_text="Ej. Caja, Bar, Cocina fría, Cocina caliente.")
    uso = models.CharField(max_length=3, choices=Uso.choices, default=Uso.COMANDA)
    conexion = models.CharField(max_length=3, choices=Conexion.choices, default=Conexion.RED)
    direccion = models.CharField(max_length=100, blank=True, help_text="IP:puerto (ej. 192.168.1.50:9100) o nombre en el equipo.")
    ancho_papel = models.PositiveSmallIntegerField("Ancho del papel (mm)", default=80)
    copias = models.PositiveSmallIntegerField(default=1)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ["punto_venta", "uso", "nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.get_uso_display()})"


class CategoriaCarta(models.Model):
    """Categorías de la carta: Bebidas, Entradas, Ensaladas, Platos fuertes, Postres…"""

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="categorias_carta")
    nombre = models.CharField(max_length=80)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["empresa", "orden", "nombre"]
        unique_together = [("empresa", "nombre")]
        verbose_name = "categoría de la carta"
        verbose_name_plural = "categorías de la carta"

    def __str__(self):
        return self.nombre


class RutaImpresion(models.Model):
    """En cada punto de venta, a qué impresora va cada categoría de la carta."""

    punto_venta = models.ForeignKey(PuntoVenta, on_delete=models.CASCADE, related_name="rutas")
    categoria = models.ForeignKey(CategoriaCarta, on_delete=models.CASCADE, related_name="rutas")
    impresora = models.ForeignKey(Impresora, on_delete=models.CASCADE, related_name="rutas")

    class Meta:
        unique_together = [("punto_venta", "categoria")]
        verbose_name = "ruta de impresión"
        verbose_name_plural = "rutas de impresión"

    def clean(self):
        if self.impresora.punto_venta_id != self.punto_venta_id:
            raise ValidationError("La impresora debe ser de este punto de venta.")
        if self.impresora.uso != Impresora.Uso.COMANDA:
            raise ValidationError("Las categorías se envían a impresoras de comanda, no a la de salida.")


class Impuesto(models.TextChoices):
    SEGUN_TARIFA = "AUT", "Según la tarifa del ítem"
    INC = "INC", "Impoconsumo"
    IVA = "IVA", "IVA"
    NINGUNO = "NIN", "Sin impuesto"


class ListaPrecios(models.Model):
    """Precios distintos a los de la carta para un canal o un punto de venta (ej. «Para llevar», «Domicilio»).

    El punto de venta dice qué lista usa en mesa, para llevar y a domicilio; si no tiene lista o el ítem no está
    en ella, se cobra el precio de la carta.
    """

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="listas_precios")
    nombre = models.CharField(max_length=80)
    activa = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["empresa", "nombre"]
        constraints = [models.UniqueConstraint(fields=["empresa", "nombre"], name="lista_precios_unica")]
        verbose_name = "lista de precios"
        verbose_name_plural = "listas de precios"

    def __str__(self):
        return self.nombre


class ItemCarta(models.Model):
    """Lo que se vende: un plato (receta) o un producto de reventa, con su categoría y precio.

    El impuesto depende del canal: el mismo producto puede llevar impoconsumo en la mesa (expendio de comidas y
    bebidas) e IVA cuando se vende para llevar (venta del bien), o ninguno (p. ej. tiendas del grupo 1 del SIMPLE).
    """

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="carta")
    categoria = models.ForeignKey(CategoriaCarta, on_delete=models.PROTECT, related_name="items")
    receta = models.ForeignKey("inventario.Receta", on_delete=models.PROTECT, null=True, blank=True)
    producto = models.ForeignKey("inventario.ProductoEmpresa", on_delete=models.PROTECT, null=True, blank=True)
    nombre = models.CharField(max_length=150)
    codigo = models.CharField(max_length=30, blank=True)
    precio = models.DecimalField("Precio de carta (con impuestos)", max_digits=12, decimal_places=2)
    tarifa_inc = models.DecimalField("Impoconsumo (%)", max_digits=5, decimal_places=2, default=Decimal("8"))
    tarifa_iva = models.DecimalField("IVA (%)", max_digits=5, decimal_places=2, default=0)
    impuesto_mesa = models.CharField("Impuesto en mesa y barra", max_length=3, choices=Impuesto.choices,
                                     default=Impuesto.SEGUN_TARIFA)
    impuesto_llevar = models.CharField("Impuesto para llevar", max_length=3, choices=Impuesto.choices,
                                       default=Impuesto.SEGUN_TARIFA)
    impuesto_domicilio = models.CharField("Impuesto a domicilio", max_length=3, choices=Impuesto.choices,
                                          default=Impuesto.SEGUN_TARIFA)
    favorito = models.BooleanField(default=False)
    activo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["empresa", "categoria", "nombre"]
        verbose_name = "ítem de la carta"
        verbose_name_plural = "carta"

    def __str__(self):
        return f"{self.nombre} ${self.precio:,.0f}"

    def precio_en(self, punto, canal):
        """Precio de la lista que el punto de venta usa en ese canal; si no hay, el de la carta."""
        lista_id = {"LLE": punto.lista_llevar_id, "DOM": punto.lista_domicilio_id}.get(canal, punto.lista_mesa_id)
        if lista_id:
            p = PrecioLista.objects.filter(lista_id=lista_id, lista__activa=True, item=self).values_list("precio", flat=True).first()
            if p is not None:
                return p
        return self.precio

    def clean(self):
        if bool(self.receta_id) == bool(self.producto_id):
            raise ValidationError("Cada ítem de la carta es un plato (receta) o un producto de reventa.")
        usa = {self.impuesto_mesa, self.impuesto_llevar, self.impuesto_domicilio}
        if Impuesto.SEGUN_TARIFA in usa and self.tarifa_inc and self.tarifa_iva:
            raise ValidationError("Con impoconsumo e IVA a la vez, indique en cada canal cuál se cobra.")
        if Impuesto.INC in usa and not self.tarifa_inc:
            raise ValidationError({"tarifa_inc": "Algún canal lleva impoconsumo: indique la tarifa (ej. 8)."})
        if Impuesto.IVA in usa and not self.tarifa_iva:
            raise ValidationError({"tarifa_iva": "Algún canal lleva IVA: indique la tarifa (ej. 19 o 5)."})

    def impuesto(self, canal):
        """(tarifa de impoconsumo, tarifa de IVA) que se cobran en el canal de la venta."""
        regla = {"LLE": self.impuesto_llevar, "DOM": self.impuesto_domicilio}.get(canal, self.impuesto_mesa)
        if regla == Impuesto.SEGUN_TARIFA:
            regla = Impuesto.IVA if self.tarifa_iva else Impuesto.INC
        if regla == Impuesto.INC:
            return self.tarifa_inc, Decimal("0")
        if regla == Impuesto.IVA:
            return Decimal("0"), self.tarifa_iva
        return Decimal("0"), Decimal("0")


class PrecioLista(models.Model):
    lista = models.ForeignKey(ListaPrecios, on_delete=models.CASCADE, related_name="precios")
    item = models.ForeignKey(ItemCarta, on_delete=models.CASCADE, related_name="precios_lista")
    precio = models.DecimalField("Precio (con impuestos)", max_digits=12, decimal_places=2)
    history = HistoricalRecords()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["lista", "item"], name="precio_lista_unico")]
        verbose_name = "precio de lista"
        verbose_name_plural = "precios de lista"

    def clean(self):
        if self.lista_id and self.item_id and self.lista.empresa_id != self.item.empresa_id:
            raise ValidationError("La lista y el ítem deben ser de la misma empresa.")
        if self.precio is not None and self.precio < 0:
            raise ValidationError({"precio": "El precio no puede ser negativo."})


# ====================================================================== selecciones
class GrupoSeleccion(models.Model):
    """Ej. "Término de la carne", "Caja de sushi", "Bolsa de seguridad", "Acompañamiento"."""

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="grupos_seleccion")
    nombre = models.CharField(max_length=100)
    obligatorio = models.BooleanField(default=False)
    minimo = models.PositiveSmallIntegerField(default=0)
    maximo = models.PositiveSmallIntegerField(default=1)
    history = HistoricalRecords()

    class Meta:
        verbose_name = "grupo de selección"
        verbose_name_plural = "grupos de selección"

    def __str__(self):
        return self.nombre

    def clean(self):
        if self.maximo and self.minimo > self.maximo:
            raise ValidationError("El mínimo no puede ser mayor que el máximo.")
        if self.obligatorio and self.minimo == 0:
            self.minimo = 1


class OpcionSeleccion(models.Model):
    grupo = models.ForeignKey(GrupoSeleccion, on_delete=models.CASCADE, related_name="opciones")
    nombre = models.CharField(max_length=100)
    ajuste_precio = models.DecimalField("Cambia el precio en", max_digits=12, decimal_places=2, default=0,
                                        help_text="Con impuestos incluidos, como el precio de carta. 0 = no cambia.")
    producto = models.ForeignKey("inventario.ProductoEmpresa", on_delete=models.PROTECT, null=True, blank=True,
                                 help_text="Lo que descuenta del inventario (ej. la caja o la bolsa).")
    receta = models.ForeignKey("inventario.Receta", on_delete=models.PROTECT, null=True, blank=True,
                               help_text="O una preparación (ej. salsa adicional).")
    cantidad = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    unidad = models.ForeignKey("inventario.UnidadMedida", on_delete=models.PROTECT, null=True, blank=True)
    por_defecto = models.BooleanField(default=False)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["grupo", "orden", "nombre"]

    def __str__(self):
        return f"{self.grupo}: {self.nombre}"

    def clean(self):
        if self.producto_id and self.receta_id:
            raise ValidationError("La opción descuenta un producto o una preparación, no ambos.")
        if (self.producto_id or self.receta_id) and not self.unidad_id:
            raise ValidationError({"unidad": "Indique la unidad de lo que se descuenta."})


class SeleccionItem(models.Model):
    """Qué grupos de selección se preguntan al vender cada ítem de la carta."""

    item = models.ForeignKey(ItemCarta, on_delete=models.CASCADE, related_name="selecciones")
    grupo = models.ForeignKey(GrupoSeleccion, on_delete=models.CASCADE, related_name="items")
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        unique_together = [("item", "grupo")]
        ordering = ["item", "orden"]


# ====================================================================== caja
class Turno(models.Model):
    class Estado(models.TextChoices):
        ABIERTO = "ABI", "Abierto"
        CERRADO = "CER", "Cerrado, pendiente de revisión del administrador"
        REVISADO = "REV", "Revisado por el administrador, pendiente de contabilidad"
        CONTABILIZADO = "CON", "Recibido por contabilidad"

    punto_venta = models.ForeignKey(PuntoVenta, on_delete=models.PROTECT, related_name="turnos")
    cajero = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="turnos_pos")
    abierto = models.DateTimeField(auto_now_add=True)
    base_inicial = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cerrado = models.DateTimeField(null=True, blank=True)
    efectivo_contado = models.DecimalField("Arqueo (contado a ciegas)", max_digits=14, decimal_places=2, null=True, blank=True)
    efectivo_esperado = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    diferencia = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    observacion_cierre = models.CharField(max_length=250, blank=True)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.ABIERTO)
    revisado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    revisado = models.DateTimeField(null=True, blank=True)
    nota_revision = models.CharField("Nota del administrador", max_length=300, blank=True)
    recibido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    recibido = models.DateTimeField("Recibido por contabilidad", null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["-abierto"]

    def __str__(self):
        return f"Turno {self.pk} · {self.punto_venta} · {self.cajero}"


class MovimientoCaja(models.Model):
    class Tipo(models.TextChoices):
        INGRESO = "ING", "Ingreso de efectivo"
        RETIRO = "RET", "Retiro de efectivo"

    turno = models.ForeignKey(Turno, on_delete=models.PROTECT, related_name="movimientos")
    tipo = models.CharField(max_length=3, choices=Tipo.choices)
    valor = models.DecimalField(max_digits=14, decimal_places=2)
    motivo = models.CharField(max_length=200)
    soporte = models.FileField(upload_to="pos/soportes/%Y/%m/", blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)


# ====================================================================== ventas
class Venta(models.Model):
    class Canal(models.TextChoices):
        MESA = "MES", "Mesa"
        DOMICILIO = "DOM", "Domicilio"
        LLEVAR = "LLE", "Para llevar"
        BARRA = "BAR", "Barra"

    class Estado(models.TextChoices):
        ABIERTA = "ABI", "Pre-cuenta"
        CERRADA = "CER", "Cerrada, pendiente de envío a la DIAN"
        ENVIADA = "ENV", "Enviada a la DIAN"
        RECHAZADA = "REC", "Rechazada por la DIAN"
        ANULADA = "ANU", "Anulada"

    punto_venta = models.ForeignKey(PuntoVenta, on_delete=models.PROTECT, related_name="ventas")
    turno = models.ForeignKey(Turno, on_delete=models.PROTECT, null=True, blank=True, related_name="ventas")
    canal = models.CharField(max_length=3, choices=Canal.choices, default=Canal.MESA)
    mesa = models.CharField(max_length=30, blank=True, help_text="Nombre de la mesa o del cliente (barra, llevar, domicilio).")
    mesa_ref = models.ForeignKey(Mesa, on_delete=models.PROTECT, null=True, blank=True, related_name="cuentas")
    personas = models.PositiveSmallIntegerField(default=1)
    resolucion = models.ForeignKey("facturacion_electronica.ResolucionNumeracion", on_delete=models.PROTECT, null=True,
                                   blank=True, related_name="+")
    mesero = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cliente = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT, null=True, blank=True,
                                help_text="Vacío = consumidor final.")
    numero = models.CharField(max_length=30, blank=True)
    propina_modo = models.CharField(max_length=3, choices=Modo.choices, default=Modo.PORCENTAJE)
    propina_valor = models.DecimalField("Propina (% o valor según el modo)", max_digits=12, decimal_places=2, null=True,
                                        blank=True, help_text="Vacío = la sugerida del punto de venta.")
    recargo_modo = models.CharField(max_length=3, choices=Modo.choices, blank=True,
                                    help_text="Vacío = el configurado en el punto de venta.")
    recargo_valor = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    domicilio_por = models.CharField(max_length=3, choices=Domicilio.choices, blank=True,
                                     help_text="Vacío = el del punto de venta.")
    integracion = models.ForeignKey(IntegracionDomicilios, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="ventas", help_text="Plataforma de domicilios de donde llegó la orden.")
    orden_externa = models.CharField("N.º de orden en la plataforma", max_length=80, blank=True)
    # Totales guardados al cerrar
    base = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    inc = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    iva = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    propina = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    recargo_domicilio = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cambio = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.ABIERTA)
    cude = models.CharField(max_length=120, blank=True)
    respuesta_dian = models.CharField(max_length=300, blank=True)
    creada = models.DateTimeField(auto_now_add=True)
    cerrada = models.DateTimeField(null=True, blank=True)
    cerrada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    history = HistoricalRecords()

    class Meta:
        ordering = ["-creada"]
        constraints = [
            models.UniqueConstraint(fields=["mesa_ref"], condition=models.Q(estado="ABI"), name="una_cuenta_abierta_por_mesa"),
            models.UniqueConstraint(fields=["integracion", "orden_externa"], condition=~models.Q(orden_externa=""),
                                    name="orden_de_plataforma_una_sola_vez"),
        ]

    def __str__(self):
        return self.numero or f"Pre-cuenta {self.pk}"


class Comanda(models.Model):
    """Lo que se envía a una impresora de preparación. Un agente local la imprime y la marca."""

    class Estado(models.TextChoices):
        PENDIENTE = "PEN", "Por imprimir"
        IMPRESA = "IMP", "Impresa"
        LISTA = "LIS", "Lista para entregar"
        ENTREGADA = "ENT", "Entregada"

    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="comandas")
    impresora = models.ForeignKey(Impresora, on_delete=models.PROTECT, null=True, blank=True, related_name="comandas")
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.PENDIENTE)
    creada = models.DateTimeField(auto_now_add=True)
    impresa = models.DateTimeField(null=True, blank=True)
    lista = models.DateTimeField(null=True, blank=True)
    entregada = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["creada"]


class LineaVenta(models.Model):
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="lineas")
    item = models.ForeignKey(ItemCarta, on_delete=models.PROTECT, related_name="+")
    comanda = models.ForeignKey(Comanda, on_delete=models.SET_NULL, null=True, blank=True, related_name="lineas")
    descripcion = models.CharField(max_length=200)
    cantidad = models.DecimalField(max_digits=10, decimal_places=3, default=1)
    precio_unitario = models.DecimalField("Precio de carta (con impuestos)", max_digits=12, decimal_places=2)
    tarifa_inc = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("8"))
    tarifa_iva = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    observaciones = models.CharField(max_length=200, blank=True)

    def __str__(self):
        return f"{self.cantidad} × {self.descripcion}"


class SeleccionLinea(models.Model):
    linea = models.ForeignKey(LineaVenta, on_delete=models.CASCADE, related_name="selecciones")
    opcion = models.ForeignKey(OpcionSeleccion, on_delete=models.PROTECT)
    ajuste_precio = models.DecimalField(max_digits=12, decimal_places=2, default=0)


class Pago(models.Model):
    TIPOS_TARJETA = ("Crédito", "Débito")

    class Forma(models.TextChoices):
        EFECTIVO = "EFE", "Efectivo"
        TARJETA = "TAR", "Tarjeta"
        LINEA = "LIN", "Pago en línea"

    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="pagos")
    forma = models.CharField(max_length=3, choices=Forma.choices)
    tipo = models.CharField(max_length=40, blank=True,
                            help_text="Tarjeta: solo Crédito o Débito (no se discrimina franquicia ni datáfono). "
                                      "Pago en línea: Nequi, Daviplata, QR…")
    referencia = models.CharField("Voucher o referencia", max_length=60, blank=True)
    valor = models.DecimalField(max_digits=14, decimal_places=2)
    forma_pago = models.ForeignKey("empresas.FormaPago", on_delete=models.PROTECT, null=True, blank=True,
                                   help_text="Cuenta de caja o banco donde entra el dinero.")


class MovimientoVenta(models.Model):
    """Asiento contable de la venta cerrada (va directo a Contabilidad)."""

    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="asiento")
    cuenta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True)
    descripcion = models.CharField(max_length=200)
    debito = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    credito = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    tercero = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT, null=True, blank=True)


class ConsumoInventario(models.Model):
    """Descargue teórico por receta: base del costo de venta teórico vs. real."""

    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name="consumos")
    producto = models.ForeignKey("inventario.ProductoEmpresa", on_delete=models.PROTECT)
    cantidad = models.DecimalField("Cantidad en la unidad del producto", max_digits=14, decimal_places=4)
    costo = models.DecimalField(max_digits=14, decimal_places=2)
