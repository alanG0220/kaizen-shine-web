"""
Módulo administrativo: control de tareas de la firma (estilo tablero).

Cada tarea es una obligación de un cliente en un periodo (Retención de noviembre, PILA de diciembre,
conciliaciones…), con analista, revisor, fecha límite legal y fecha interna. Los tableros son las
responsabilidades (Retención, IVA, Régimen SIMPLE, Impuestos Bogotá, PILA, Contabilidad mensual…).
Todo queda medible: cumplimiento a tiempo, vencidas y carga por analista.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from simple_history.models import HistoricalRecords


class Integrante(models.Model):
    """Persona del equipo de la firma. Puede o no tener usuario en el sistema todavía."""

    class Rol(models.TextChoices):
        GERENTE = "GER", "Gerente"
        JEFE_CALIDAD = "JCA", "Jefe de calidad"
        REVISOR = "REV", "Revisor"
        ANALISTA = "ANA", "Analista"

    organizacion = models.ForeignKey("empresas.Organizacion", on_delete=models.CASCADE, related_name="integrantes")
    nombre = models.CharField(max_length=120)
    rol = models.CharField(max_length=3, choices=Rol.choices, default=Rol.ANALISTA)
    correo = models.EmailField(blank=True)
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="integrante")
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nombre"]
        unique_together = [("organizacion", "nombre")]

    def __str__(self):
        return self.nombre

    @property
    def revisa(self):
        return self.rol in (self.Rol.GERENTE, self.Rol.JEFE_CALIDAD, self.Rol.REVISOR)


class Responsabilidad(models.Model):
    """Un tablero: agrupa obligaciones (Retención en la fuente, IVA, Impuestos Bogotá, PILA…)."""

    organizacion = models.ForeignKey("empresas.Organizacion", on_delete=models.CASCADE, related_name="responsabilidades")
    nombre = models.CharField(max_length=80)
    color = models.CharField(max_length=7, default="#579bfc")
    orden = models.PositiveSmallIntegerField(default=0)
    activa = models.BooleanField(default=True, help_text="Inactiva: sus obligaciones no se asignan ni generan tareas.")

    class Meta:
        ordering = ["orden", "nombre"]
        unique_together = [("organizacion", "nombre")]
        verbose_name_plural = "responsabilidades"

    def __str__(self):
        return self.nombre


class Obligacion(models.Model):
    class Calculo(models.TextChoices):
        DIGITO = "DIG", "Por último dígito del NIT"
        PILA = "PIL", "PILA: día hábil por los dos últimos dígitos (Decreto 1990 de 2016)"
        TODOS = "TOD", "Misma fecha para todos"

    responsabilidad = models.ForeignKey(Responsabilidad, on_delete=models.CASCADE, related_name="obligaciones")
    nombre = models.CharField(max_length=80)
    abreviatura = models.CharField(max_length=20, blank=True)
    calculo = models.CharField("Cómo se calcula la fecha", max_length=3, choices=Calculo.choices, default=Calculo.DIGITO)
    requiere_revision = models.BooleanField(default=True, help_text="Las declaraciones no se presentan sin revisión.")
    dias_internos = models.PositiveSmallIntegerField(
        "Días hábiles de anticipación (fecha interna)", default=3)
    activa = models.BooleanField(default=True, help_text="Inactiva: no se asigna a clientes ni genera tareas.")

    class Meta:
        ordering = ["responsabilidad__orden", "nombre"]
        unique_together = [("responsabilidad", "nombre")]
        verbose_name_plural = "obligaciones"

    def __str__(self):
        return self.nombre


class Vencimiento(models.Model):
    """Calendario: fecha límite por obligación, periodo y clave (último dígito, día hábil de PILA o «Todos»)."""

    obligacion = models.ForeignKey(Obligacion, on_delete=models.CASCADE, related_name="vencimientos")
    periodo = models.CharField(max_length=80)
    clave = models.CharField("Último dígito / día hábil / Todos", max_length=10, default="Todos")
    fecha = models.DateField()
    fuente = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["fecha"]
        unique_together = [("obligacion", "periodo", "clave")]

    def __str__(self):
        return f"{self.obligacion} · {self.periodo} · {self.clave}: {self.fecha:%d/%m/%Y}"


class Festivo(models.Model):
    fecha = models.DateField(unique=True)
    nombre = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["fecha"]

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y} {self.nombre}"


class FichaCliente(models.Model):
    """Datos de servicio del cliente para la firma: analista, revisor, obligaciones y avisos."""

    empresa = models.OneToOneField("empresas.Empresa", on_delete=models.CASCADE, related_name="ficha")
    tipo_persona = models.CharField(max_length=20, blank=True)
    regimen = models.CharField(max_length=20, blank=True)
    analista = models.ForeignKey(Integrante, on_delete=models.SET_NULL, null=True, blank=True, related_name="clientes")
    revisor = models.ForeignKey(Integrante, on_delete=models.SET_NULL, null=True, blank=True, related_name="clientes_revisa")
    obligaciones = models.ManyToManyField(Obligacion, blank=True, related_name="clientes",
                                          help_text="Con estas se generan las tareas de cada periodo.")
    correo_avisos = models.EmailField("Correo del cliente para avisos", blank=True)
    contacto = models.CharField(max_length=120, blank=True)
    observaciones = models.TextField(blank=True)
    honorario_mensual = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    cobro = models.CharField(max_length=20, blank=True, help_text="Mensual o anual.")
    factura = models.CharField("Quién factura", max_length=120, blank=True)
    carpeta_drive = models.URLField("Carpeta del cliente en Drive", max_length=500, blank=True)
    boveda_url = models.URLField("Carpeta de claves del cliente en Bitwarden", max_length=500, blank=True,
                                 help_text="Solo el enlace. Las contraseñas viven en Bitwarden, nunca en Kaizen.")
    manual = models.JSONField("Manual operativo del cliente", default=dict, blank=True,
                              help_text="Información general, responsables, documentos, procedimientos, particularidades, fechas, "
                                        "accesos (sin contraseñas), observaciones, indicadores y control de cambios.")
    manual_actualizado = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    def __str__(self):
        return f"Ficha {self.empresa}"


class Tarea(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = "PEN", "Pendiente"
        PREPARACION = "PRE", "En preparación"
        REVISION = "REV", "En revisión"
        DEVUELTA = "DEV", "Devuelta con observaciones"
        SIN_PAGO = "PSP", "Presentada sin pago"
        PAGADA = "PAG", "Presentada y pagada"
        ENTREGADA = "ENT", "Entregada"
        NO_APLICA = "NA", "No aplica"

    class Aviso(models.TextChoices):
        PENDIENTE = "PEN", "Pendiente"
        ENVIADO = "ENV", "Enviado"
        NO_APLICA = "NA", "No aplica"

    CIERRAN = (Estado.PAGADA, Estado.ENTREGADA, Estado.NO_APLICA)
    PRESENTADAS = (Estado.SIN_PAGO, Estado.PAGADA)

    organizacion = models.ForeignKey("empresas.Organizacion", on_delete=models.CASCADE, related_name="tareas")
    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="tareas")
    obligacion = models.ForeignKey(Obligacion, on_delete=models.PROTECT, related_name="tareas")
    periodo = models.CharField(max_length=80)
    analista = models.ForeignKey(Integrante, on_delete=models.SET_NULL, null=True, blank=True, related_name="tareas")
    revisor = models.ForeignKey(Integrante, on_delete=models.SET_NULL, null=True, blank=True, related_name="tareas_revisa")
    fecha_limite = models.DateField(null=True, blank=True)
    fecha_interna = models.DateField(null=True, blank=True)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.PENDIENTE)
    entregado = models.BooleanField(default=False)
    cumplida_en = models.DateTimeField(null=True, blank=True, help_text="Cuándo quedó cumplida (para medir a tiempo).")
    fecha_presentacion = models.DateField(null=True, blank=True)
    numero_formulario = models.CharField(max_length=40, blank=True)
    valor_pagado = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    revisado_por = models.ForeignKey(Integrante, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    fecha_revision = models.DateField(null=True, blank=True)
    soporte = models.URLField("Soporte (enlace de Drive)", max_length=500, blank=True)
    aviso_cliente = models.CharField(max_length=3, choices=Aviso.choices, default=Aviso.PENDIENTE)
    observaciones = models.TextField(blank=True)
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["fecha_limite", "empresa__razon_social"]
        unique_together = [("empresa", "obligacion", "periodo")]
        indexes = [models.Index(fields=["organizacion", "estado"]), models.Index(fields=["organizacion", "fecha_limite"])]

    def __str__(self):
        return f"{self.empresa} · {self.obligacion} · {self.periodo}"

    @property
    def cumplida(self):
        return self.entregado or self.estado in self.CIERRAN

    def clean(self):
        if self.empresa_id and self.organizacion_id and self.empresa.organizacion_id != self.organizacion_id:
            raise ValidationError({"empresa": "El cliente debe ser de la misma organización."})
        if (self.estado in self.PRESENTADAS and self.obligacion_id and self.obligacion.requiere_revision
                and not self.revisado_por_id):
            raise ValidationError({"estado": "Sin revisión no se presenta: registre quién revisó antes de marcarla presentada."})


class Comentario(models.Model):
    """Actualizaciones de la tarea (conversación del equipo, como en un tablero)."""

    tarea = models.ForeignKey(Tarea, on_delete=models.CASCADE, related_name="comentarios")
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    texto = models.TextField()
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado"]


class SeguimientoCliente(models.Model):
    """Bitácora del cliente: reuniones, llamadas, entregas, novedades y compromisos con fecha."""

    class Tipo(models.TextChoices):
        REUNION = "REU", "Reunión"
        LLAMADA = "LLA", "Llamada"
        WHATSAPP = "WA", "WhatsApp"
        CORREO = "COR", "Correo"
        ENTREGA = "ENT", "Entrega de informe"
        NOVEDAD = "NOV", "Novedad"
        NOTA = "NOT", "Nota"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="seguimientos")
    tipo = models.CharField(max_length=3, choices=Tipo.choices, default=Tipo.NOTA)
    texto = models.TextField()
    compromiso = models.CharField(max_length=300, blank=True)
    fecha_compromiso = models.DateField(null=True, blank=True)
    responsable = models.ForeignKey(Integrante, on_delete=models.SET_NULL, null=True, blank=True, related_name="compromisos")
    cumplido = models.BooleanField(default=False)
    usuario = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado"]


class PasoRutina(models.Model):
    """Un paso de un procedimiento del manual operativo, para hacer en un mes concreto (la rutina mensual del cliente)."""

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="rutina")
    periodo = models.DateField(help_text="Primer día del mes.")
    procedimiento = models.CharField(max_length=200)
    orden = models.PositiveSmallIntegerField(default=0)
    actividad = models.CharField(max_length=500)
    responsable = models.CharField(max_length=120, blank=True)
    evidencia = models.CharField(max_length=200, blank=True)
    hecho = models.BooleanField(default=False)
    hecho_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    hecho_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["periodo", "id"]
        indexes = [models.Index(fields=["empresa", "periodo"])]


class EntregaCliente(models.Model):
    """Un documento que el cliente debe entregar en una ventana de tiempo (según la frecuencia del manual)."""

    class Frecuencia(models.TextChoices):
        DIARIA = "D", "Diaria"
        SEMANAL = "S", "Semanal"
        QUINCENAL = "Q", "Quincenal"
        MENSUAL = "M", "Mensual"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="entregas")
    documento = models.CharField(max_length=200)
    frecuencia = models.CharField(max_length=1, choices=Frecuencia.choices)
    medio = models.CharField(max_length=120, blank=True)
    desde = models.DateField()
    hasta = models.DateField()
    esperado = models.DateField(help_text="Desde esta fecha se le recuerda al cliente si no ha entregado.")
    recibido = models.BooleanField(default=False)
    recibido_en = models.DateTimeField(null=True, blank=True)
    recibido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    avisos = models.PositiveSmallIntegerField(default=0)
    ultimo_aviso = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-desde", "documento"]
        constraints = [models.UniqueConstraint(fields=["empresa", "documento", "desde"], name="entrega_unica_por_ventana")]


class InformeMensual(models.Model):
    """Informe mensual al cliente. En borrador se calcula al abrirlo; al emitirlo queda congelado (lo que se le envió)."""

    class Estado(models.TextChoices):
        BORRADOR = "BOR", "Borrador"
        EMITIDO = "EMI", "Emitido"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="informes_mensuales")
    periodo = models.DateField(help_text="Primer día del mes.")
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.BORRADOR)
    observaciones = models.TextField("Comentarios del analista para el cliente", blank=True)
    datos = models.JSONField(default=dict, blank=True)
    emitido_en = models.DateTimeField(null=True, blank=True)
    emitido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    enviado_a = models.CharField(max_length=254, blank=True)
    enviado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-periodo"]
        constraints = [models.UniqueConstraint(fields=["empresa", "periodo"], name="informe_mensual_unico")]


def _ruta_soporte(instancia, nombre):
    import uuid

    extension = nombre.rsplit(".", 1)[-1].lower() if "." in nombre else "bin"
    return f"soportes/{instancia.empresa_id}/{timezone.now():%Y/%m}/{uuid.uuid4().hex}.{extension}"


class SoporteCliente(models.Model):
    """Archivo que el cliente sube desde su portal (facturas, extractos, cierres de caja…). Se guarda privado."""

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="soportes")
    entrega = models.ForeignKey(EntregaCliente, on_delete=models.SET_NULL, null=True, blank=True, related_name="soportes")
    archivo = models.FileField(upload_to=_ruta_soporte, max_length=300)
    nombre = models.CharField("Nombre original", max_length=200)
    tamano = models.PositiveIntegerField(default=0)
    descripcion = models.CharField(max_length=300, blank=True)
    subido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)
    revisado = models.BooleanField(default=False)

    class Meta:
        ordering = ["-creado"]
