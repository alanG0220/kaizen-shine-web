"""
Maestros de la empresa cliente, al estilo SIIGO:
empresa → sede (centro de costo) → bodega, plan de cuentas, tipos de comprobante,
y acceso de usuarios por empresa con rol.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from simple_history.models import HistoricalRecords

from .modulos import CHOICES as MODULOS
from .tipos_documento import CHOICES as CLASES_DOCUMENTO


def _hoy():
    from django.utils import timezone

    return timezone.localdate()


class Organizacion(models.Model):
    """
    Inquilino (tenant) del SaaS: Kaizen u otra firma contable suscrita.
    Cada organización tiene sus empresas clientes y sus usuarios, y no ve nada de otra.
    """

    class Plan(models.TextChoices):
        PRUEBA = "PRUEBA", "Prueba"
        BASICO = "BASICO", "Básico"
        PRO = "PRO", "Profesional"

    nombre = models.CharField(max_length=200)
    nit = models.CharField(max_length=15, unique=True)
    slug = models.SlugField("Identificador corto", unique=True)
    plan = models.CharField(max_length=6, choices=Plan.choices, default=Plan.PRUEBA)
    max_empresas = models.PositiveIntegerField(default=5)
    max_usuarios = models.PositiveIntegerField(default=5)
    exigir_segundo_factor = models.BooleanField(
        "Exigir segundo factor a sus usuarios", default=False,
        help_text="Al entrar, cada usuario debe activar y usar el código de su app de autenticación.")
    activa = models.BooleanField(default=True)
    creada = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name = "organización"
        verbose_name_plural = "organizaciones"

    def __str__(self):
        return self.nombre


class PerfilUsuario(models.Model):
    """
    A qué organización pertenece cada usuario y de qué tipo es.
    - INTERNO: personal de la firma (Kaizen). Puede tener varias empresas y cambiar entre ellas con el selector.
    - CLIENTE: persona de una empresa cliente. Queda fija en SU empresa: sin selector, solo ve esa empresa.
    Los operadores de la plataforma (Kaizen) son superusuarios.
    """

    class Tipo(models.TextChoices):
        INTERNO = "INT", "Personal de la firma"
        CLIENTE = "CLI", "Usuario de la empresa cliente"

    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="perfil")
    organizacion = models.ForeignKey(Organizacion, on_delete=models.PROTECT, related_name="usuarios")
    tipo = models.CharField(max_length=3, choices=Tipo.choices, default=Tipo.INTERNO)
    empresa_cliente = models.ForeignKey(
        "Empresa", on_delete=models.PROTECT, null=True, blank=True, related_name="usuarios_cliente",
        help_text="Solo para usuarios cliente: la única empresa que pueden ver.",
    )
    admin_organizacion = models.BooleanField(
        "Administrador de su organización", default=False,
        help_text="Ve todas las empresas y usuarios de su organización (solo personal interno).",
    )
    history = HistoricalRecords()

    def __str__(self):
        return f"{self.usuario} · {self.organizacion}"

    @property
    def es_cliente(self):
        return self.tipo == self.Tipo.CLIENTE

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.es_cliente:
            if self.empresa_cliente is None:
                raise ValidationError("Un usuario cliente debe tener su empresa.")
            if self.empresa_cliente.organizacion_id != self.organizacion_id:
                raise ValidationError("La empresa del cliente debe ser de la misma organización.")
            if self.admin_organizacion:
                raise ValidationError("Un usuario cliente no puede ser administrador de la organización.")
        elif self.empresa_cliente_id:
            raise ValidationError("Solo los usuarios cliente tienen empresa fija.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


class Empresa(models.Model):
    class Programa(models.TextChoices):
        SIIGO = "SIIGO", "SIIGO Nube"
        WORLD_OFFICE = "WO", "World Office"
        KAIZEN = "KAI", "Kaizen (contabilidad propia)"

    organizacion = models.ForeignKey(Organizacion, on_delete=models.PROTECT, related_name="empresas")
    nit = models.CharField(max_length=15)
    dv = models.CharField("DV", max_length=1, blank=True)
    razon_social = models.CharField(max_length=200)
    programa_contable = models.CharField(max_length=5, choices=Programa.choices)
    # Condición tributaria
    agente_retencion = models.BooleanField("Agente de retención en la fuente", default=True)
    agente_retencion_iva = models.BooleanField(
        "Agente de retención de IVA", default=False,
        help_text="Grandes contribuyentes y quienes la DIAN designe. Define si se practica ReteIVA.",
    )
    gran_contribuyente = models.BooleanField(default=False)
    autorretenedor = models.BooleanField(default=False)
    regimen_simple = models.BooleanField(default=False)
    grupos_simple = models.JSONField(
        "Grupo del SIMPLE de cada cuenta de ingresos", default=dict, blank=True,
        help_text="{\"4140\": 3, \"4135\": 2}: grupo de actividad (art. 908) para separar los ingresos en el formulario 2593.",
    )
    responsabilidades = models.CharField(
        "Responsabilidades del RUT (casilla 53)", max_length=120, blank=True,
        help_text="Códigos separados por coma, ej. 05,07,48,52.",
    )
    datos_rut = models.JSONField(
        "Datos leídos del RUT", default=dict, blank=True,
        help_text="Dirección, municipio, actividades CIIU, representante legal y fecha del formulario.",
    )
    municipios_ica = models.CharField(
        "Municipios donde es agente de ReteICA (códigos DANE separados por coma, ej. 11001)", max_length=200, blank=True
    )
    activa = models.BooleanField(default=True)
    aprendizaje_aprobaciones = models.PositiveSmallIntegerField(
        "Aprobaciones seguidas para automatizar", default=3,
        help_text="Cuántas veces seguidas debe aprobarse un proveedor sin corrección para que la próxima salga sola.",
    )
    aprobacion_automatica = models.BooleanField(
        "Aprobar automáticamente lo que viene de reglas automáticas", default=False,
        help_text="Si está apagado, esas facturas quedan listas para aprobar en lote con un clic.",
    )
    es_plantilla = models.BooleanField(
        "Es plantilla", default=False,
        help_text="Empresa modelo solo para guardar parametrización (no recibe documentos).",
    )
    plantilla_publica = models.BooleanField(
        "Plantilla disponible para todas las organizaciones", default=False,
        help_text="Solo la plataforma Kaizen puede publicar plantillas (ej. 'Restaurante SIIGO').",
    )
    history = HistoricalRecords()

    class Meta:
        ordering = ["razon_social"]
        # La misma empresa puede ser cliente de dos firmas distintas: cada una tiene su copia aislada.
        unique_together = [("organizacion", "nit")]

    def __str__(self):
        return f"{self.razon_social} ({self.nit})"

    def clean(self):
        from django.core.exceptions import ValidationError

        if self._state.adding and self.organizacion_id:
            usadas = Empresa.objects.filter(organizacion_id=self.organizacion_id).count()
            if usadas >= self.organizacion.max_empresas:
                raise ValidationError(
                    f"La organización llegó al límite de {self.organizacion.max_empresas} empresas de su plan."
                )


class ModuloEmpresa(models.Model):
    """Módulo contratado por una empresa (venta por módulos: solo POS, solo nómina, etc.)."""

    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="modulos")
    modulo = models.CharField(max_length=4, choices=MODULOS)
    activo = models.BooleanField(default=True)
    desde = models.DateField(default=_hoy)
    hasta = models.DateField(null=True, blank=True, help_text="Vacío = sin fecha de fin.")
    nota = models.CharField("Nota comercial (plan, contrato)", max_length=200, blank=True)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("empresa", "modulo")]
        ordering = ["empresa", "modulo"]
        verbose_name = "módulo contratado"
        verbose_name_plural = "módulos contratados"

    def __str__(self):
        return f"{self.empresa} · {self.get_modulo_display()}"


class Sede(models.Model):
    """Equivale al centro de costo de SIIGO."""

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="sedes")
    nombre = models.CharField(max_length=120)
    municipio = models.CharField("Municipio (código DANE)", max_length=10, blank=True)
    centro_costo = models.CharField(max_length=20)
    id_externo = models.CharField("ID en SIIGO / World Office", max_length=60, blank=True)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("empresa", "centro_costo")]
        ordering = ["empresa", "nombre"]

    def __str__(self):
        return f"{self.nombre} [{self.centro_costo}]"


class Bodega(models.Model):
    sede = models.ForeignKey(Sede, on_delete=models.PROTECT, related_name="bodegas")
    nombre = models.CharField(max_length=120)
    codigo_programa = models.CharField("Código en SIIGO / World Office", max_length=20)
    id_externo = models.CharField("ID en SIIGO / World Office", max_length=60, blank=True)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("sede", "codigo_programa")]

    def __str__(self):
        return f"{self.nombre} [{self.codigo_programa}]"


class CuentaPUCBase(models.Model):
    """PUC comercial (Decreto 2650 de 1993) hasta subcuenta (6 dígitos): el catálogo común a todas las empresas.
    Cada empresa recibe una copia que puede activar o desactivar; las auxiliares (8 dígitos) las crea ella."""

    codigo = models.CharField(max_length=6, unique=True)
    nombre = models.CharField(max_length=200)
    activa_por_defecto = models.BooleanField(
        default=True, help_text="Las cuentas derogadas (ajustes por inflación, corrección monetaria) llegan inactivas.")

    class Meta:
        ordering = ["codigo"]
        verbose_name = "cuenta del PUC comercial"
        verbose_name_plural = "PUC comercial (catálogo base)"

    def __str__(self):
        return f"{self.codigo} {self.nombre}"


class CuentaPUC(models.Model):
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="cuentas")
    codigo = models.CharField(max_length=12)
    nombre = models.CharField(max_length=200)
    movimiento = models.BooleanField("Acepta movimiento", default=True)
    activa = models.BooleanField(default=True, help_text="Una cuenta inactiva no se puede usar en comprobantes nuevos.")
    history = HistoricalRecords()

    NIVELES = {1: "Clase", 2: "Grupo", 4: "Cuenta", 6: "Subcuenta"}

    @property
    def nivel(self):
        return self.NIVELES.get(len(self.codigo), "Auxiliar")

    class Meta:
        unique_together = [("empresa", "codigo")]
        ordering = ["empresa", "codigo"]
        verbose_name = "cuenta PUC"
        verbose_name_plural = "plan de cuentas"

    def __str__(self):
        return f"{self.codigo} {self.nombre}"


class TipoComprobante(models.Model):
    """
    Tipo de comprobante, como los document-types de SIIGO Nube
    (una empresa puede tener varios del mismo tipo, ej. dos FC).
    """

    class Clase:  # compatibilidad: el catálogo completo está en tipos_documento.py
        FACTURA, NOTA_CREDITO, NOTA_DEBITO, DOC_SOPORTE, CONTABLE = "FC", "NC", "ND", "DS", "CC"

    OPCIONES_COPIABLES = ("titulo", "habilita_reteiva", "habilita_reteica", "maneja_aiu", "incluye_decimales",
                          "otros_impuestos_cargo")

    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="comprobantes")
    clase = models.CharField(max_length=3, choices=CLASES_DOCUMENTO)
    codigo_programa = models.CharField("Código en el programa contable", max_length=20)
    nombre = models.CharField(max_length=100)
    titulo = models.CharField("Título impreso en el documento", max_length=100, blank=True)
    habilita_reteiva = models.BooleanField("Permite ReteIVA", default=True)
    habilita_reteica = models.BooleanField("Permite ReteICA", default=True)
    maneja_aiu = models.BooleanField("Maneja AIU (administración, imprevistos y utilidad)", default=False)
    incluye_decimales = models.BooleanField(default=False)
    otros_impuestos_cargo = models.BooleanField("Otros impuestos cargo (bebidas, ultraprocesados…)", default=False)
    cuenta_descuentos = models.ForeignKey(CuentaPUC, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                          help_text="Cuenta para descuentos por ítem.")
    id_externo = models.CharField("ID en SIIGO / World Office", max_length=60, blank=True)
    pide_centro_costo = models.BooleanField(default=False)
    centro_costo_obligatorio = models.BooleanField(default=False)
    centro_costo_defecto = models.ForeignKey(
        "Sede", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    consecutivo_automatico = models.BooleanField(default=True)
    por_defecto = models.BooleanField("Usar por defecto para esta clase", default=False)
    activo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("empresa", "clase", "codigo_programa")]

    def __str__(self):
        return f"{self.clase}-{self.codigo_programa} {self.nombre}"

    @property
    def definicion(self):
        from .tipos_documento import POR_CODIGO

        return POR_CODIGO.get(self.clase)


class Impuesto(models.Model):
    """
    Impuestos y retenciones de la empresa con su cuenta contable.

    Mejora Kaizen frente a SIIGO: allí cada impuesto se crea a mano, con cualquier
    tarifa y cualquier cuenta (se ven ReteICA del 10 por mil contabilizados en la
    cuenta del 13,8). Aquí las retenciones son PREDETERMINADAS: nacen de la tabla
    legal vigente (clave_legal), con su propia cuenta auxiliar bajo la cuenta PUC
    que fija la ley; no se aceptan tarifas manuales ni cuentas de otra tarifa.
    """

    class Tipo(models.TextChoices):
        IVA = "IVA", "IVA"
        INC = "INC", "Impuesto al consumo"
        RETEFUENTE = "RTF", "Retención en la fuente"
        RETEIVA = "RIV", "ReteIVA"
        RETEICA = "RIC", "ReteICA"
        BEBIDAS = "IBA", "Bebidas azucaradas"
        ULTRAPROCESADOS = "IUP", "Comestibles ultraprocesados"
        AD_VALOREM = "ADV", "Ad-Valorem"

    RETENCIONES = ("RTF", "RIV", "RIC")

    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="impuestos")
    tipo = models.CharField(max_length=3, choices=Tipo.choices)
    nombre = models.CharField(max_length=120)
    porcentaje = models.DecimalField("Tarifa (%)", max_digits=7, decimal_places=4,
                                     help_text="ReteICA también en %: 13,8 por mil = 1,38 %.")
    por_valor = models.BooleanField("Se liquida por valor (no por %)", default=False)
    cuenta = models.ForeignKey(CuentaPUC, on_delete=models.PROTECT, null=True, blank=True,
                               help_text="Cuenta de compras (la que usa la causación).")
    cuenta_ventas = models.ForeignKey(CuentaPUC, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    cuenta_devolucion_ventas = models.ForeignKey(CuentaPUC, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    cuenta_devolucion_compras = models.ForeignKey(CuentaPUC, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    concepto = models.CharField("Concepto de retención (ej. compras, servicios)", max_length=60, blank=True)
    municipio = models.CharField("Municipio (solo ReteICA)", max_length=10, blank=True)
    clave_legal = models.CharField("Tarifa legal", max_length=60, blank=True, db_index=True,
                                   help_text="Une el impuesto con la tabla de tarifas, ej. RIC:11001:13.800.")
    predeterminado = models.BooleanField("Creado por Kaizen desde la tabla legal", default=False)
    id_externo = models.CharField("ID en SIIGO / World Office", max_length=60, blank=True)
    activo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["empresa", "tipo", "nombre"]

    def __str__(self):
        return f"{self.get_tipo_display()} {self.nombre} {self.porcentaje}%"

    def clean(self):
        from .impuestos import errores_impuesto

        errores = errores_impuesto(self)
        if errores:
            raise ValidationError(errores)


class FormaPago(models.Model):
    """Formas de pago (payment-types de SIIGO): crédito a proveedores, caja, bancos."""

    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="formas_pago")
    nombre = models.CharField(max_length=100)
    cuenta = models.ForeignKey(CuentaPUC, on_delete=models.PROTECT, null=True, blank=True)
    es_credito = models.BooleanField("Crédito (cuenta por pagar)", default=True)
    id_externo = models.CharField("ID en SIIGO / World Office", max_length=60, blank=True)
    por_defecto = models.BooleanField(default=False)

    def __str__(self):
        return self.nombre


class Acceso(models.Model):
    """Qué empresas ve cada usuario y con qué rol."""

    class Rol(models.TextChoices):
        AUXILIAR = "AUX", "Auxiliar"
        CONTADOR = "CON", "Contador"

    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="accesos")
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE, related_name="accesos")
    rol = models.CharField(max_length=3, choices=Rol.choices)
    history = HistoricalRecords()

    class Meta:
        unique_together = [("usuario", "empresa")]

    def __str__(self):
        return f"{self.usuario} → {self.empresa} ({self.get_rol_display()})"

    def clean(self):
        from django.core.exceptions import ValidationError

        perfil = getattr(self.usuario, "perfil", None)
        if perfil is None or perfil.organizacion_id != self.empresa.organizacion_id:
            raise ValidationError("El usuario y la empresa deben ser de la misma organización.")
        if perfil.es_cliente:
            raise ValidationError("Los usuarios cliente no reciben accesos: ya están fijos en su empresa.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)


def organizacion_de(usuario):
    perfil = getattr(usuario, "perfil", None)
    return perfil.organizacion if perfil else None


def es_plataforma(usuario):
    """Operador de la plataforma (Kaizen): ve todas las organizaciones."""
    return usuario.is_superuser


def es_admin_org(usuario):
    perfil = getattr(usuario, "perfil", None)
    return bool(perfil and perfil.admin_organizacion and not perfil.es_cliente)


def es_cliente(usuario):
    perfil = getattr(usuario, "perfil", None)
    return bool(perfil and perfil.es_cliente)


def empresas_de(usuario):
    """
    Empresas visibles para un usuario:
    - operador de plataforma (Kaizen): todas;
    - administrador de organización: todas las de SU organización;
    - auxiliar/contador: solo las asignadas en Accesos, y solo de su organización;
    - usuario cliente: únicamente su empresa.
    Una organización suspendida no ve nada.
    """
    if es_plataforma(usuario):
        return Empresa.objects.all()
    org = organizacion_de(usuario)
    if org is None or not org.activa:
        return Empresa.objects.none()
    if es_cliente(usuario):
        return Empresa.objects.filter(pk=usuario.perfil.empresa_cliente_id, organizacion=org)
    if es_admin_org(usuario):
        return Empresa.objects.filter(organizacion=org)
    return Empresa.objects.filter(organizacion=org, accesos__usuario=usuario)
