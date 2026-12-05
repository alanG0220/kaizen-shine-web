"""
Parametrización para operar como Proveedor Tecnológico de la DIAN (fase 6).

Por ahora solo guarda configuración; no firma ni envía documentos.

Regla de seguridad: PIN del software, clave técnica, certificado y su contraseña
NUNCA se guardan en la base de datos. Aquí solo va el NOMBRE del secreto
(variable de entorno o gestor de secretos) donde vive el valor real.
"""
from django.db import models
from simple_history.models import HistoricalRecords


class Ambiente(models.TextChoices):
    HABILITACION = "2", "Habilitación (pruebas)"
    PRODUCCION = "1", "Producción"


class ProveedorTecnologico(models.Model):
    """Datos de Kaizen como Proveedor Tecnológico (un solo registro)."""

    nit = models.CharField(max_length=15)
    dv = models.CharField(max_length=1)
    razon_social = models.CharField(max_length=200)
    ambiente = models.CharField(max_length=1, choices=Ambiente.choices, default=Ambiente.HABILITACION)
    software_id = models.CharField("Identificador del software (DIAN)", max_length=60, blank=True)
    secreto_pin_software = models.CharField("Nombre del secreto con el PIN del software", max_length=80, blank=True)
    secreto_certificado = models.CharField("Nombre del secreto con el certificado de firma (.p12)", max_length=80, blank=True)
    secreto_clave_certificado = models.CharField("Nombre del secreto con la clave del certificado", max_length=80, blank=True)
    certificado_vence = models.DateField("Vencimiento del certificado de firma", null=True, blank=True)
    url_servicio_habilitacion = models.URLField(blank=True)
    url_servicio_produccion = models.URLField(blank=True)
    resolucion_habilitacion_pt = models.CharField("Resolución/acto de habilitación como PT", max_length=60, blank=True)
    fecha_habilitacion_pt = models.DateField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = "proveedor tecnológico"
        verbose_name_plural = "proveedor tecnológico"

    def __str__(self):
        return f"{self.razon_social} — {self.get_ambiente_display()}"


class ConfiguracionEmisor(models.Model):
    """Una empresa cliente que factura electrónicamente a través de Kaizen."""

    class Estado(models.TextChoices):
        INACTIVO = "INA", "Sin iniciar"
        SET_PRUEBAS = "SET", "En set de pruebas"
        HABILITADO = "HAB", "Habilitado"
        PRODUCCION = "PRO", "En producción"

    empresa = models.OneToOneField("empresas.Empresa", on_delete=models.CASCADE, related_name="config_fe")
    ambiente = models.CharField(max_length=1, choices=Ambiente.choices, default=Ambiente.HABILITACION)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.INACTIVO)
    test_set_id = models.CharField("TestSetId del set de pruebas", max_length=60, blank=True)
    usa_software_propio_pt = models.BooleanField("Usa el software de Kaizen como PT", default=True)
    correo_recepcion = models.EmailField("Correo para documentos recibidos", blank=True)
    correo_envio = models.EmailField("Correo remitente de facturas", blank=True)
    # Eventos RADIAN (acuse, recibo de bien/servicio, aceptación, reclamo)
    eventos_radian = models.BooleanField("Gestiona eventos RADIAN", default=False)
    # Modo «Software propio / desarrollo adquirido»: cada empresa registra el software Kaizen en su portal DIAN.
    # Lo secreto se guarda cifrado y nunca se devuelve por la API.
    software_id = models.CharField("ID del software (portal DIAN de la empresa)", max_length=60, blank=True)
    pin_cifrado = models.TextField(blank=True)
    certificado_cifrado = models.TextField(blank=True, help_text="Archivo .p12 de firma digital, cifrado.")
    clave_certificado_cifrada = models.TextField(blank=True)
    # Contabilización de las facturas de venta y sus notas (si la empresa lleva la contabilidad en Kaizen)
    cuenta_ingresos = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                        verbose_name="Cuenta de ingresos (41)")
    cuenta_devoluciones = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True,
                                            related_name="+", verbose_name="Devoluciones en ventas (4175)",
                                            help_text="Vacía: las notas crédito se llevan a la cuenta de ingresos.")
    cuenta_cartera = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                       verbose_name="Clientes, ventas a crédito (1305)")
    cuenta_contado = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                       verbose_name="Caja o banco, ventas de contado (11)")
    cuenta_tarjeta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True,
                                       related_name="+", verbose_name="Ventas con tarjeta (1305)",
                                       help_text="Contado pagado con tarjeta: queda por cobrar a la franquicia hasta el abono.")
    cuenta_iva = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                   verbose_name="IVA generado (2408)")
    cuenta_inc = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                   verbose_name="Impoconsumo generado (2408 / 2495)")
    certificado_titular = models.CharField(max_length=300, blank=True)
    certificado_vence = models.DateField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = "emisor de facturación electrónica"
        verbose_name_plural = "emisores de facturación electrónica"

    def __str__(self):
        return f"{self.empresa} — {self.get_estado_display()}"


class TipoDocumentoElectronico(models.TextChoices):
    FACTURA_VENTA = "01", "Factura electrónica de venta"
    FACTURA_EXPORTACION = "02", "Factura de exportación"
    CONTINGENCIA = "03", "Factura de contingencia"
    NOTA_CREDITO = "91", "Nota crédito"
    NOTA_DEBITO = "92", "Nota débito"
    DOCUMENTO_SOPORTE = "05", "Documento soporte"
    NOTA_AJUSTE_DS = "95", "Nota de ajuste a documento soporte"
    POS_ELECTRONICO = "20", "Documento equivalente POS electrónico"
    NOMINA = "102", "Nómina electrónica"
    NOMINA_AJUSTE = "103", "Nota de ajuste de nómina"


class ResolucionNumeracion(models.Model):
    """Rango de numeración autorizado por la DIAN (formulario 1876)."""

    emisor = models.ForeignKey(ConfiguracionEmisor, on_delete=models.CASCADE, related_name="resoluciones")
    tipo_documento = models.CharField(max_length=3, choices=TipoDocumentoElectronico.choices)
    numero_resolucion = models.CharField(max_length=30)
    fecha_resolucion = models.DateField()
    prefijo = models.CharField(max_length=4, blank=True)
    desde = models.PositiveBigIntegerField()
    hasta = models.PositiveBigIntegerField()
    vigencia_desde = models.DateField()
    vigencia_hasta = models.DateField()
    secreto_clave_tecnica = models.CharField("Nombre del secreto con la clave técnica", max_length=80, blank=True)
    clave_tecnica_cifrada = models.TextField(blank=True, help_text="Clave técnica del rango (portal DIAN), cifrada.")
    consecutivo_actual = models.PositiveBigIntegerField(default=0)
    sede = models.ForeignKey("empresas.Sede", on_delete=models.PROTECT, null=True, blank=True)
    activa = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = "resolución de numeración"
        verbose_name_plural = "resoluciones de numeración"
        constraints = [
            models.CheckConstraint(condition=models.Q(hasta__gte=models.F("desde")), name="rango_valido"),
        ]

    def __str__(self):
        return f"{self.prefijo}{self.desde}-{self.hasta} ({self.get_tipo_documento_display()})"

    @property
    def disponibles(self):
        return self.hasta - max(self.consecutivo_actual, self.desde - 1)


class RequisitoHabilitacion(models.Model):
    """
    Lista de control de requisitos para la habilitación como Proveedor Tecnológico
    (Resolución DIAN 000165 de 2023, art. 55). Se precarga y se va marcando.
    """

    codigo = models.CharField(max_length=20, unique=True)
    requisito = models.CharField(max_length=200)
    detalle = models.TextField(blank=True)
    actualizacion_anual = models.BooleanField(default=False)
    cumple = models.BooleanField(default=False)
    evidencia = models.CharField("Dónde está la evidencia", max_length=250, blank=True)
    responsable = models.CharField(max_length=120, blank=True)
    fecha_ultima_actualizacion = models.DateField(null=True, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)
    history = HistoricalRecords()

    class Meta:
        ordering = ["orden"]
        verbose_name = "requisito de habilitación PT"
        verbose_name_plural = "requisitos de habilitación PT"

    def __str__(self):
        return f"{'✔' if self.cumple else '✘'} {self.requisito}"


class EventoRADIAN(models.Model):
    """
    Eventos que el RECEPTOR de una factura electrónica de venta a crédito envía a la DIAN
    (RADIAN). Orden: 030 acuse → 032 recibo del bien o servicio → 033 aceptación expresa
    (o 031 reclamo en lugar de la aceptación). La aceptación tácita (034) la registra el emisor.
    Se envían firmados por el software de facturación de la empresa (propio o de un PT).
    """

    class Tipo(models.TextChoices):
        ACUSE = "030", "Acuse de recibo de la factura"
        RECLAMO = "031", "Reclamo de la factura"
        RECIBO_BIEN = "032", "Recibo del bien o prestación del servicio"
        ACEPTACION = "033", "Aceptación expresa"

    class Estado(models.TextChoices):
        EN_COLA = "COL", "En cola"
        ENVIADO = "ENV", "Aceptado por la DIAN"
        RECHAZADO = "REC", "Rechazado por la DIAN"
        ERROR = "ERR", "Error de envío"

    class MotivoReclamo(models.TextChoices):
        INCONSISTENCIAS = "01", "Documento con inconsistencias"
        NO_ENTREGADA = "02", "Mercancía no entregada totalmente"
        ENTREGA_PARCIAL = "03", "Mercancía no entregada parcialmente"
        SERVICIO_NO_PRESTADO = "04", "Servicio no prestado"

    documento = models.ForeignKey("documentos.Documento", on_delete=models.PROTECT, related_name="eventos_radian")
    tipo = models.CharField(max_length=3, choices=Tipo.choices)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.EN_COLA)
    motivo_reclamo = models.CharField(max_length=2, choices=MotivoReclamo.choices, blank=True)
    recibido_por = models.CharField("Persona que recibe (nombre y documento)", max_length=150, blank=True)
    lote = models.CharField(max_length=40, blank=True)
    cude = models.CharField("CUDE del evento", max_length=120, blank=True)
    mensaje = models.CharField(max_length=250, blank=True)
    creado_por = models.ForeignKey("auth.User", on_delete=models.PROTECT)
    creado = models.DateTimeField(auto_now_add=True)
    enviado = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["documento", "tipo"]
        constraints = [
            models.UniqueConstraint(
                fields=["documento", "tipo"], condition=~models.Q(estado__in=["REC", "ERR"]),
                name="un_evento_vigente_por_tipo",
            ),
        ]
        verbose_name = "evento RADIAN"
        verbose_name_plural = "eventos RADIAN"

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.documento}"


class DocumentoElectronico(models.Model):
    """Cada documento emitido a la DIAN: XML firmado, CUFE/CUDE y respuesta. No se borra."""

    class Estado(models.TextChoices):
        GENERADO = "GEN", "Generado"
        ENVIADO = "ENV", "Enviado, en validación"
        ACEPTADO = "ACE", "Aceptado por la DIAN"
        RECHAZADO = "REC", "Rechazado por la DIAN"
        ERROR = "ERR", "No se pudo enviar"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.PROTECT, related_name="documentos_electronicos")
    tipo = models.CharField(max_length=3, choices=TipoDocumentoElectronico.choices)
    ambiente = models.CharField(max_length=1, choices=Ambiente.choices)
    resolucion = models.ForeignKey(ResolucionNumeracion, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    prefijo = models.CharField(max_length=4, blank=True)
    numero = models.PositiveBigIntegerField()
    fecha = models.DateTimeField()
    adquirente_documento = models.CharField(max_length=20)
    adquirente_nombre = models.CharField(max_length=250)
    total = models.DecimalField(max_digits=18, decimal_places=2)
    cufe = models.CharField("CUFE/CUDE", max_length=96, db_index=True)
    nombre_archivo = models.CharField(max_length=60)
    xml_firmado = models.TextField()
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.GENERADO)
    set_pruebas = models.BooleanField(default=False)
    track_id = models.CharField(max_length=100, blank=True)
    respuesta = models.TextField(blank=True)
    errores = models.TextField(blank=True)
    application_response = models.TextField(blank=True)
    origen = models.CharField(max_length=60, blank=True, help_text="pos.venta:15, ventas.factura:3…")
    referencia = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="notas",
                                   help_text="Factura que corrige una nota crédito o débito.")
    concepto = models.CharField("Concepto de corrección (DIAN)", max_length=1, blank=True)
    contable = models.JSONField(default=dict, blank=True,
                                help_text="Documento soporte: cuentas de gasto, por pagar y retención elegidas al emitirlo")
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-creado"]
        constraints = [models.UniqueConstraint(fields=["empresa", "tipo", "ambiente", "prefijo", "numero"],
                                               name="documento_electronico_unico")]
        verbose_name = "documento electrónico"
        verbose_name_plural = "documentos electrónicos"

    def __str__(self):
        return f"{self.get_tipo_display()} {self.prefijo}{self.numero} — {self.get_estado_display()}"
