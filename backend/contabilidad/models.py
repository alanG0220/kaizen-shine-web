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
    FACTURACION = "FAC", "Facturación de venta"
    NOMINA = "NOM", "Comprobante de nómina"
    PRODUCCION = "PRO", "Producción e inventario"
    SALDOS_INICIALES = "INI", "Saldos iniciales"
    ANULACION = "ANU", "Anulación (reverso)"
    CIERRE = "CIE", "Cierre del ejercicio"
    ACTIVOS = "ACF", "Activos fijos (depreciación y bajas)"
    ABONOS = "ABO", "Abonos de tarjetas y plataformas"
    BANCOS = "NBA", "Notas bancarias (conciliación)"
    RECIBO = "RC", "Recibo de caja"
    EGRESO = "CE", "Comprobante de egreso"
    COMPRA = "FCO", "Factura de compra"
    LIQUIDACION = "LIQ", "Comprobante de liquidación de contrato"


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


# ============================================================================ activos fijos
class GrupoActivo(models.TextChoices):
    """Grupos del PUC (Decreto 2650) con su depreciación acumulada (1592), su gasto (5160/5260) y la vida útil
    que resulta de las tasas máximas fiscales del art. 137 del E.T. El contador puede cambiar la vida útil."""

    TERRENOS = "TER", "Terrenos (no se deprecian)"
    CONSTRUCCIONES = "CON", "Construcciones y edificaciones"
    MAQUINARIA = "MAQ", "Maquinaria y equipo"
    OFICINA = "OFI", "Equipo de oficina (muebles y enseres)"
    COMPUTO = "COM", "Equipo de computación y comunicación"
    MEDICO = "MED", "Equipo médico-científico"
    RESTAURANTE = "RES", "Equipo de hoteles y restaurantes"
    TRANSPORTE = "TRA", "Flota y equipo de transporte"
    ACUEDUCTOS = "ACU", "Acueductos, plantas y redes"
    ENVASES = "ENV", "Envases y empaques"
    OTRO = "OTR", "Otro (cuentas a mano)"


# grupo: (cuenta del activo, depreciación acumulada, sufijo del gasto en 5160/5260, utilidad en venta, vida útil en años)
CUENTAS_GRUPO = {
    "TER": ("1504", "", "", "424504", 0),
    "CON": ("1516", "159205", "05", "424516", 45),
    "MAQ": ("1520", "159210", "10", "424520", 10),
    "OFI": ("1524", "159215", "15", "424524", 10),
    "COM": ("1528", "159220", "20", "424528", 5),
    "MED": ("1532", "159225", "25", "424532", 8),
    "RES": ("1536", "159230", "30", "424536", 10),
    "TRA": ("1540", "159235", "35", "424540", 10),
    "ACU": ("1556", "159255", "55", "424556", 40),
    "ENV": ("1562", "159265", "65", "424562", 5),
    "OTR": ("15", "1592", "", "4245", 0),
}


class ActivoFijo(models.Model):
    """Propiedad, planta y equipo de la empresa, con su depreciación en línea recta mes a mes."""

    class Area(models.TextChoices):
        ADMINISTRACION = "ADM", "Administración (5160)"
        VENTAS = "VEN", "Ventas (5260)"

    class Estado(models.TextChoices):
        ACTIVO = "ACT", "En uso"
        VENDIDO = "VEN", "Vendido"
        RETIRADO = "RET", "Dado de baja"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="activos_fijos")
    codigo = models.CharField("Código o placa", max_length=30)
    nombre = models.CharField(max_length=150)
    grupo = models.CharField(max_length=3, choices=GrupoActivo.choices)
    area = models.CharField("Gasto de", max_length=3, choices=Area.choices, default=Area.ADMINISTRACION)
    cuenta_activo = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, related_name="+")
    cuenta_depreciacion = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True,
                                            related_name="+", help_text="1592. Vacío en terrenos.")
    cuenta_gasto = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+", help_text="5160 (administración) o 5260 (ventas).")
    centro_costo = models.ForeignKey("empresas.Sede", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    proveedor = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    factura = models.CharField(max_length=40, blank=True)
    serie = models.CharField("Serie / marca / modelo", max_length=120, blank=True)
    ubicacion = models.CharField("Ubicación o responsable", max_length=120, blank=True)
    fecha_compra = models.DateField()
    inicio_depreciacion = models.DateField(help_text="Mes desde el que se deprecia (normalmente el de compra o el de uso).")
    costo = models.DecimalField(max_digits=18, decimal_places=2)
    valor_residual = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    vida_util_meses = models.PositiveIntegerField(default=0, help_text="0 = no se deprecia (terrenos).")
    # Para activos que llegan de otro programa: lo ya depreciado antes de Kaizen
    depreciacion_inicial = models.DecimalField("Depreciación acumulada al cargarlo", max_digits=18, decimal_places=2,
                                               default=0)
    meses_depreciados_inicial = models.PositiveIntegerField("Meses ya depreciados al cargarlo", default=0)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.ACTIVO)
    fecha_baja = models.DateField(null=True, blank=True)
    comprobante_baja = models.ForeignKey("Comprobante", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    creado = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["empresa", "codigo"]
        constraints = [models.UniqueConstraint(fields=["empresa", "codigo"], name="activo_codigo_unico")]
        verbose_name = "activo fijo"
        verbose_name_plural = "activos fijos"

    def __str__(self):
        return f"{self.codigo} {self.nombre}"


class DepreciacionActivo(models.Model):
    """Lo depreciado de un activo en un mes. Se borra si se anula el comprobante del mes, para volver a correrlo."""

    activo = models.ForeignKey(ActivoFijo, on_delete=models.CASCADE, related_name="depreciaciones")
    anio = models.PositiveSmallIntegerField()
    mes = models.PositiveSmallIntegerField()
    valor = models.DecimalField(max_digits=18, decimal_places=2)
    comprobante = models.ForeignKey("Comprobante", on_delete=models.PROTECT, related_name="depreciaciones")

    class Meta:
        ordering = ["activo", "anio", "mes"]
        constraints = [models.UniqueConstraint(fields=["activo", "anio", "mes"], name="depreciacion_mes_unica")]


class VentasExternas(models.Model):
    """
    Cuentas para contabilizar las ventas que un cliente registra en otro POS (Gama, SoftRestaurant, Intuipos…).
    Una configuración por empresa y sistema; las formas de pago del reporte se asocian una a una con su cuenta.
    """

    class Sistema(models.TextChoices):
        GAMA = "GAMA", "Ventas por punto"
        SOFT = "SOFT", "Ventas por día"
        INTU = "INTU", "Matriz de caja por día"
        SIIGO = "SIGP", "Reporte de ventas por caja (SIIGO POS)"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="ventas_externas")
    sistema = models.CharField(max_length=4, choices=Sistema.choices)
    cuenta_ingresos = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, related_name="+", null=True)
    cuenta_descuentos = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, related_name="+", null=True, blank=True,
                                          help_text="Vacía: los ingresos se registran netos de descuentos.")
    cuenta_impuesto = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, related_name="+", null=True)
    cuenta_propinas = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, related_name="+", null=True,
                                        help_text="Cuenta 28: la propina es de los trabajadores, no ingreso.")
    cuenta_domicilios = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, related_name="+", null=True, blank=True)
    cuenta_por_identificar = models.ForeignKey(
        "empresas.CuentaPUC", on_delete=models.PROTECT, related_name="+", null=True,
        help_text="Donde queda el total del día cuando el reporte no trae formas de pago (se reclasifica después).")
    formas = models.JSONField(default=dict, blank=True, help_text="{nombre de la forma de pago en el reporte: id de la cuenta}")
    tarifa_incluida = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True,
        help_text="Para reportes que no separan el impuesto: % incluido en el precio (8 = impoconsumo). Vacío: Kaizen lo deduce.")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["empresa", "sistema"], name="ventas_externas_unica")]

    def __str__(self):
        return f"{self.empresa} · {self.get_sistema_display()}"


class ExtractoBancario(models.Model):
    """Extracto de una cuenta de bancos (1110/1120) de un periodo, para conciliarlo contra la contabilidad."""

    class Estado(models.TextChoices):
        ABIERTO = "ABI", "En conciliación"
        CERRADO = "CER", "Conciliado"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="extractos")
    cuenta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, related_name="+")
    desde = models.DateField()
    hasta = models.DateField()
    saldo_inicial = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    saldo_final = models.DecimalField("Saldo final según el banco", max_digits=18, decimal_places=2)
    archivo = models.CharField(max_length=200, blank=True)
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.ABIERTO)
    creado = models.DateTimeField(auto_now_add=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    cerrado = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-hasta"]
        constraints = [models.UniqueConstraint(fields=["cuenta", "desde", "hasta"], name="extracto_unico_por_periodo")]

    def __str__(self):
        return f"{self.cuenta.codigo} {self.desde:%Y-%m-%d} a {self.hasta:%Y-%m-%d}"


class LineaExtracto(models.Model):
    """Un movimiento del extracto. Conciliada = cruzada con un movimiento contable de la cuenta (uno a uno)."""

    extracto = models.ForeignKey(ExtractoBancario, on_delete=models.CASCADE, related_name="lineas")
    fecha = models.DateField()
    descripcion = models.CharField(max_length=300, blank=True)
    referencia = models.CharField(max_length=80, blank=True)
    valor = models.DecimalField(max_digits=18, decimal_places=2, help_text="Positivo: entra al banco; negativo: sale.")
    movimiento = models.OneToOneField(Movimiento, on_delete=models.SET_NULL, null=True, blank=True, related_name="conciliacion")
    automatica = models.BooleanField(default=False)

    class Meta:
        ordering = ["fecha", "id"]


class ConfiguracionExogena(models.Model):
    """
    Qué cuenta va a qué formato y concepto de la exógena, y los topes de cuantías menores. Viene con valores sugeridos
    que el contador valida (los conceptos y topes cambian con las resoluciones de la DIAN y de Hacienda de Bogotá).
    """

    empresa = models.OneToOneField("empresas.Empresa", on_delete=models.CASCADE, related_name="exogena")
    mapeo = models.JSONField(default=list, blank=True, help_text="[{formato, prefijo, concepto}] — gana el prefijo más largo")
    topes = models.JSONField(default=dict, blank=True, help_text="{formato: valor}: por debajo se agrupa en cuantías menores")
    validada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    validada_en = models.DateTimeField(null=True, blank=True)
    actualizada = models.DateTimeField(auto_now=True)


class PagoProgramado(models.Model):
    """Pago recurrente de la empresa (servicios, arriendo, nómina, impuestos…): avisa cuándo vence y arma el egreso."""

    class Categoria(models.TextChoices):
        SERVICIOS = "SER", "Servicios públicos"
        ARRIENDO = "ARR", "Arriendo"
        NOMINA = "NOM", "Nómina y seguridad social"
        IMPUESTOS = "IMP", "Impuestos"
        CREDITO = "CRE", "Créditos y leasing"
        SEGUROS = "SEG", "Seguros"
        SUSCRIPCIONES = "SUS", "Software y suscripciones"
        OTRO = "OTR", "Otro"

    class Frecuencia(models.TextChoices):
        QUINCENAL = "QUI", "Quincenal"
        MENSUAL = "MEN", "Mensual"
        BIMESTRAL = "BIM", "Bimestral"
        TRIMESTRAL = "TRI", "Trimestral"
        CUATRIMESTRAL = "CUA", "Cuatrimestral"
        SEMESTRAL = "SEM", "Semestral"
        ANUAL = "ANU", "Anual"

    MESES = {"MEN": 1, "BIM": 2, "TRI": 3, "CUA": 4, "SEM": 6, "ANU": 12}

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="pagos_programados")
    categoria = models.CharField(max_length=3, choices=Categoria.choices, default=Categoria.SERVICIOS)
    nombre = models.CharField(max_length=120, help_text="Ej. Energía sede norte, Arriendo local, Retención en la fuente.")
    tercero = models.ForeignKey("terceros.Tercero", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    cuenta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                               help_text="Cuenta que se debita al pagar (el gasto o el pasivo que se cancela).")
    valor = models.DecimalField("Valor estimado", max_digits=18, decimal_places=2, default=0)
    frecuencia = models.CharField(max_length=3, choices=Frecuencia.choices, default=Frecuencia.MENSUAL)
    proximo = models.DateField("Próximo vencimiento")
    referencia = models.CharField("Referencia de pago o contrato", max_length=60, blank=True)
    activo = models.BooleanField(default=True)
    ultimo_pago = models.DateField(null=True, blank=True)
    ultimo_comprobante = models.ForeignKey(Comprobante, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    history = HistoricalRecords()

    class Meta:
        ordering = ["empresa", "proximo", "nombre"]

    def __str__(self):
        return f"{self.nombre} ({self.get_frecuencia_display()})"

    def siguiente(self, desde=None):
        """Fecha del vencimiento que sigue al actual (conserva el día del mes; ajusta en meses más cortos)."""
        import calendar
        from datetime import timedelta

        d = desde or self.proximo
        if self.frecuencia == self.Frecuencia.QUINCENAL:
            return d + timedelta(days=15)
        meses = d.month - 1 + self.MESES[self.frecuencia]
        anio, mes = d.year + meses // 12, meses % 12 + 1
        return d.replace(year=anio, month=mes, day=min(d.day, calendar.monthrange(anio, mes)[1]))


class CuentaBancariaTercero(models.Model):
    """Cuenta bancaria de un proveedor o empleado para pagarle, guardada por empresa (no en el tercero común):
    un cambio de cuenta en una empresa no afecta a las demás. Todo cambio queda en el historial."""

    class Tipo(models.TextChoices):
        AHORROS = "AHO", "Ahorros"
        CORRIENTE = "CTE", "Corriente"
        DEPOSITO = "DEP", "Depósito electrónico"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="cuentas_terceros")
    tercero = models.ForeignKey("terceros.Tercero", on_delete=models.CASCADE, related_name="+")
    banco = models.CharField(max_length=80)
    codigo_banco = models.CharField("Código ACH del banco", max_length=10, blank=True)
    tipo = models.CharField(max_length=3, choices=Tipo.choices, default=Tipo.AHORROS)
    numero = models.CharField(max_length=30)
    correo = models.EmailField("Correo para el aviso de pago", blank=True)
    principal = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["empresa", "tercero", "-principal"]
        unique_together = [("empresa", "tercero", "numero")]

    def __str__(self):
        return f"{self.banco} {self.get_tipo_display()} {self.numero}"


class FormatoArchivoPago(models.Model):
    """Archivo plano de pagos de un banco, parametrizable: registros de encabezado, detalle y pie con sus campos.

    Cada campo es {"campo": <dato>, "largo": n, "alinear": "izq"|"der", "relleno": " "|"0", "formato": opcional,
    "valor": texto fijo si campo = "fijo"}. Ver contabilidad/archivos_pago.py: CAMPOS y FORMATOS."""

    class Tipo(models.TextChoices):
        FIJO = "FIJ", "Ancho fijo (posiciones)"
        DELIMITADO = "DEL", "Delimitado (CSV, punto y coma…)"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="formatos_pago")
    nombre = models.CharField(max_length=80, help_text="Ej. Bancolombia PAB, Davivienda pagos masivos.")
    banco = models.CharField(max_length=80, blank=True)
    tipo = models.CharField(max_length=3, choices=Tipo.choices, default=Tipo.FIJO)
    separador = models.CharField(max_length=3, blank=True, default=",")
    extension = models.CharField(max_length=5, default="txt")
    fin_de_linea = models.CharField(max_length=4, default="CRLF", choices=[("CRLF", "Windows (CRLF)"), ("LF", "Unix (LF)")])
    encabezado = models.JSONField(default=list, blank=True)
    detalle = models.JSONField(default=list)
    pie = models.JSONField(default=list, blank=True)
    # Cuenta de la empresa desde la que sale el dinero
    cuenta_origen = models.CharField("Número de la cuenta de la empresa", max_length=30, blank=True)
    tipo_cuenta_origen = models.CharField(max_length=3, choices=CuentaBancariaTercero.Tipo.choices, default="CTE")
    cuenta_contable = models.ForeignKey("empresas.CuentaPUC", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                        help_text="Cuenta 1110 del banco, para armar el egreso.")
    codigos_tipo_cuenta = models.JSONField("Códigos que usa el banco para el tipo de cuenta", default=dict, blank=True,
                                           help_text='Ej. {"AHO": "37", "CTE": "27"}')
    activo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["empresa", "nombre"]

    def __str__(self):
        return self.nombre
