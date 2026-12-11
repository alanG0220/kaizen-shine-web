"""
Documentos recibidos de la DIAN (facturas de compra, notas crédito y débito).
Idempotentes por CUFE: cargar dos veces no duplica.
"""
from django.db import models
from simple_history.models import HistoricalRecords


class Documento(models.Model):
    class Tipo(models.TextChoices):
        FACTURA = "FC", "Factura de compra"
        NOTA_CREDITO = "NC", "Nota crédito"
        NOTA_DEBITO = "ND", "Nota débito"

    class Estado(models.TextChoices):
        IMPORTADO = "IMP", "Importado"
        PROPUESTO = "PRO", "Propuesto"
        REVISADO = "REV", "Revisado"
        APROBADO = "APR", "Aprobado"
        EXPORTADO = "EXP", "Exportado"
        PENDIENTE = "PEN", "Pendiente"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.PROTECT, related_name="documentos")
    sede = models.ForeignKey("empresas.Sede", on_delete=models.PROTECT, null=True, blank=True)
    tercero = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT, null=True, blank=True)
    cufe = models.CharField("CUFE/CUDE", max_length=120)
    tipo = models.CharField(max_length=2, choices=Tipo.choices, default=Tipo.FACTURA)
    prefijo = models.CharField(max_length=10, blank=True)
    numero = models.CharField(max_length=30, blank=True)
    fecha = models.DateField(null=True, blank=True)
    subtotal = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    iva = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    inc = models.DecimalField("Impuesto al consumo", max_digits=16, decimal_places=2, default=0)
    retenciones_informadas = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    forma_pago = models.CharField(max_length=2, blank=True, help_text="1 contado, 2 crédito (según el XML)")
    vencimiento = models.DateField(null=True, blank=True)
    xml_original = models.FileField(upload_to="xml/%Y/%m/", blank=True)
    tiene_xml = models.BooleanField(default=False)
    en_listado_dian = models.BooleanField(default=False)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.IMPORTADO)
    motivo_pendiente = models.CharField(max_length=200, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["-fecha", "prefijo", "numero"]
        indexes = [models.Index(fields=["empresa", "fecha"]), models.Index(fields=["empresa", "estado"])]
        # Único por empresa (no global): dos organizaciones pueden atender al mismo cliente.
        unique_together = [("empresa", "cufe")]

    def __str__(self):
        return f"{self.prefijo}{self.numero} {self.tercero or ''}"


class LineaDocumento(models.Model):
    documento = models.ForeignKey(Documento, on_delete=models.CASCADE, related_name="lineas")
    orden = models.PositiveIntegerField()
    descripcion = models.CharField(max_length=500)
    cantidad = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    base = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    iva = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    tarifa_iva = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    inc = models.DecimalField(max_digits=16, decimal_places=2, default=0)

    class Meta:
        ordering = ["documento", "orden"]


class SincronizacionDIAN(models.Model):
    """
    Una corrida de sincronización con la DIAN por token.
    NO guarda el token: solo quién la lanzó, el rango y el resultado.
    """

    class Estado(models.TextChoices):
        PENDIENTE = "PEN", "En cola"
        EJECUTANDO = "EJE", "Sincronizando"
        TERMINADA = "OK", "Terminada"
        ERROR = "ERR", "Con error"

    class Origen(models.TextChoices):
        TOKEN = "TOK", "Token (listado)"
        CERTIFICADO = "CER", "Certificado (XML)"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.PROTECT, related_name="sincronizaciones")
    origen = models.CharField(max_length=3, choices=Origen.choices, default=Origen.TOKEN)
    usuario = models.ForeignKey("auth.User", on_delete=models.PROTECT)
    desde = models.DateField()
    hasta = models.DateField()
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.PENDIENTE)
    iniciada = models.DateTimeField(auto_now_add=True)
    terminada = models.DateTimeField(null=True, blank=True)
    listados = models.PositiveIntegerField("Documentos en la DIAN", default=0)
    procesados = models.PositiveIntegerField(default=0)
    descargados = models.PositiveIntegerField("XML descargados", default=0)
    nuevos = models.PositiveIntegerField(default=0)
    repetidos = models.PositiveIntegerField(default=0)
    pendientes_sin_xml = models.PositiveIntegerField(default=0)
    mensaje = models.CharField(max_length=250, blank=True)
    errores = models.TextField(blank=True)

    class Meta:
        ordering = ["-iniciada"]
        verbose_name = "sincronización DIAN"
        verbose_name_plural = "sincronizaciones DIAN"

    def __str__(self):
        return f"{self.empresa} {self.desde}→{self.hasta} {self.get_estado_display()}"


class Causacion(models.Model):
    """
    Propuesta de asiento contable de un documento. Cada vez que se vuelve a causar
    se crea una versión nueva; la vigente es la de mayor versión.
    """

    class Origen(models.TextChoices):
        REGLA_AUTOMATICA = "regla_automatica", "Proveedor aprendido (automática)"
        REGLA = "regla", "Regla del proveedor"
        ITEM = "item", "Productos conocidos"
        IA = "ia", "Propuesta de la IA"
        MANUAL = "manual", "Contador"
        NINGUNA = "ninguna", "Sin historial"

    documento = models.ForeignKey(Documento, on_delete=models.CASCADE, related_name="causaciones")
    version = models.PositiveIntegerField(default=1)
    origen = models.CharField(max_length=20, choices=Origen.choices, default=Origen.NINGUNA)
    confianza = models.DecimalField(max_digits=4, decimal_places=2, default=0)
    motivo = models.CharField(max_length=300, blank=True)
    concepto_retencion = models.CharField(max_length=60, blank=True)
    avisos = models.TextField(blank=True, help_text="Uno por línea.")
    completa = models.BooleanField(default=False, help_text="Todas las líneas tienen cuenta y el asiento cuadra.")
    creada = models.DateTimeField(auto_now_add=True)
    creada_por = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        unique_together = [("documento", "version")]
        ordering = ["documento", "-version"]

    def __str__(self):
        return f"{self.documento} v{self.version}"


class MovimientoContable(models.Model):
    class Clase(models.TextChoices):
        GASTO = "GAS", "Costo, gasto o inventario"
        IVA = "IVA", "IVA descontable"
        RETENCION = "RET", "Retención"
        PAGAR = "CXP", "Cuenta por pagar"

    causacion = models.ForeignKey(Causacion, on_delete=models.CASCADE, related_name="movimientos")
    orden = models.PositiveSmallIntegerField(default=0)
    clase = models.CharField(max_length=3, choices=Clase.choices)
    cuenta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True)
    tercero = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT, null=True, blank=True)
    centro_costo = models.CharField(max_length=20, blank=True)
    descripcion = models.CharField(max_length=300, blank=True)
    linea = models.ForeignKey(LineaDocumento, on_delete=models.SET_NULL, null=True, blank=True)
    debito = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    credito = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    motivo = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["causacion", "orden"]

    def __str__(self):
        return f"{self.cuenta or 'SIN CUENTA'} D{self.debito} C{self.credito}"
