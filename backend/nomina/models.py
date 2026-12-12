"""
Nómina: empleados, periodos, novedades y liquidación con su asiento contable.

Los valores legales que cambian cada año (salario mínimo, auxilio de transporte, UVT) están en
ParametroAnual; los que cambian por ley en una fecha (jornada, recargo dominical) en reglas.py.
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from simple_history.models import HistoricalRecords

CERO = Decimal("0")


def miles(v):
    """1750905 → «1.750.905»."""
    return f"{v:,.0f}".replace(",", ".")


class ParametroAnual(models.Model):
    """Valores legales del año (globales: los fija el Gobierno y la DIAN, no la empresa)."""

    anio = models.PositiveSmallIntegerField("Año", unique=True)
    salario_minimo = models.DecimalField(max_digits=12, decimal_places=0)
    auxilio_transporte = models.DecimalField(max_digits=12, decimal_places=0)
    uvt = models.DecimalField("UVT", max_digits=10, decimal_places=0)
    fuente = models.CharField(max_length=200, blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["-anio"]
        verbose_name = "parámetros del año"
        verbose_name_plural = "parámetros por año"

    def __str__(self):
        return f"{self.anio}: SMMLV {miles(self.salario_minimo)} · AT {miles(self.auxilio_transporte)} · UVT {miles(self.uvt)}"


class ConfiguracionNomina(models.Model):
    """Condiciones de la empresa como empleador."""

    empresa = models.OneToOneField("empresas.Empresa", on_delete=models.CASCADE, related_name="config_nomina")
    exonerada_aportes = models.BooleanField(
        "Exonerada de salud, SENA e ICBF (art. 114-1 E.T.)", default=True,
        help_text="Personas jurídicas declarantes de renta: no pagan salud del empleador (8,5 %), SENA ni ICBF por los "
                  "trabajadores que ganan menos de 10 salarios mínimos.")
    arl = models.CharField("ARL", max_length=80, blank=True,
                           help_text="La elige el empleador y cubre a todos sus trabajadores (Decreto 1072 de 2015).")
    caja = models.CharField("Caja de compensación", max_length=80, blank=True,
                            help_text="La de la empresa; un trabajador de otro departamento puede tener la suya en su ficha.")
    tipo_comprobante = models.ForeignKey("empresas.TipoComprobante", on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name="+", help_text="Comprobante contable de la nómina en SIIGO / WO.")
    history = HistoricalRecords()

    def __str__(self):
        return f"Nómina de {self.empresa}"


class Concepto(models.TextChoices):
    """Conceptos con cuenta contable. El valor sugiere la cuenta del PUC."""

    SALARIO = "SAL", "Sueldos"
    EXTRAS = "EXT", "Horas extras y recargos"
    AUXILIO = "AUX", "Auxilio de transporte"
    INCAPACIDAD = "INC", "Incapacidades"
    VACACIONES_PAGADAS = "VAP", "Vacaciones disfrutadas"
    BONIFICACION = "BON", "Bonificaciones"
    AUXILIO_EXTRALEGAL = "AEX", "Auxilios extralegales"
    CESANTIAS = "CES", "Cesantías"
    INTERESES = "INT", "Intereses sobre cesantías"
    PRIMA = "PRI", "Prima de servicios"
    VACACIONES = "VAC", "Vacaciones (provisión)"
    SALUD_EMPLEADOR = "SAE", "Aporte salud empleador"
    PENSION_EMPLEADOR = "PEE", "Aporte pensión empleador"
    ARL = "ARL", "Riesgos laborales (ARL)"
    CAJA = "CCF", "Caja de compensación"
    ICBF = "ICB", "ICBF"
    SENA = "SEN", "SENA"
    # Pasivos
    SALARIOS_POR_PAGAR = "SPP", "Salarios por pagar"
    SALUD_POR_PAGAR = "SAP", "Aportes a EPS por pagar"
    PENSION_POR_PAGAR = "PEP", "Aportes a pensión y FSP por pagar"
    ARL_POR_PAGAR = "ARP", "ARL por pagar"
    PARAFISCALES_POR_PAGAR = "PAP", "Caja, ICBF y SENA por pagar"
    RETENCION = "RET", "Retención en la fuente por pagar"
    OTRAS_DEDUCCIONES = "ODE", "Otras deducciones (préstamos, libranzas)"
    CESANTIAS_POR_PAGAR = "CEP", "Cesantías consolidadas"
    INTERESES_POR_PAGAR = "INP", "Intereses sobre cesantías por pagar"
    PRIMA_POR_PAGAR = "PRP", "Prima por pagar"
    VACACIONES_POR_PAGAR = "VCP", "Vacaciones consolidadas"


# Cuentas habituales del PUC (Decreto 2650): se proponen si la empresa las tiene creadas.
CUENTA_SUGERIDA = {
    "SAL": "510506", "EXT": "510515", "AUX": "510527", "INC": "510524", "VAP": "510539", "BON": "510548",
    "CES": "510530", "INT": "510533", "PRI": "510536", "VAC": "510539",
    "SAE": "510569", "PEE": "510570", "ARL": "510568", "CCF": "510572", "ICB": "510575", "SEN": "510578",
    "SPP": "250505", "SAP": "237005", "PEP": "238030", "ARP": "237006", "PAP": "237010", "RET": "236505",
    "ODE": "237095", "CEP": "251010", "INP": "251505", "PRP": "252005", "VCP": "252505",
}


class CuentaNomina(models.Model):
    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="cuentas_nomina")
    concepto = models.CharField(max_length=3, choices=Concepto.choices)
    cuenta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, related_name="+")

    class Meta:
        unique_together = [("empresa", "concepto")]
        verbose_name = "cuenta de nómina"
        verbose_name_plural = "cuentas de nómina"

    def __str__(self):
        return f"{self.get_concepto_display()}: {self.cuenta}"


class Empleado(models.Model):
    class TipoDocumento(models.TextChoices):
        CC = "13", "Cédula de ciudadanía"
        CE = "22", "Cédula de extranjería"
        PEP = "47", "Permiso especial de permanencia"
        PPT = "48", "Permiso por protección temporal"
        PASAPORTE = "41", "Pasaporte"
        TI = "12", "Tarjeta de identidad"

    class Contrato(models.TextChoices):
        INDEFINIDO = "IND", "Término indefinido"
        FIJO = "FIJ", "Término fijo"
        OBRA = "OBR", "Obra o labor"
        APRENDIZAJE = "APR", "Aprendizaje SENA · etapa lectiva"
        APRENDIZAJE_PRODUCTIVA = "APP", "Aprendizaje SENA · etapa productiva"

    class Area(models.TextChoices):
        ADMINISTRACION = "ADM", "Administración (gasto 5105)"
        VENTAS = "VEN", "Ventas (gasto 5205)"
        COSTO = "COS", "Producción · costo (7205)"

    class Riesgo(models.TextChoices):
        I = "1", "Clase I (0,522 %)"
        II = "2", "Clase II (1,044 %)"
        III = "3", "Clase III (2,436 %)"
        IV = "4", "Clase IV (4,350 %)"
        V = "5", "Clase V (6,960 %)"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="empleados")
    tipo_documento = models.CharField(max_length=2, choices=TipoDocumento.choices, default=TipoDocumento.CC)
    documento = models.CharField(max_length=20)
    nombres = models.CharField(max_length=120)
    apellidos = models.CharField(max_length=120)
    correo = models.EmailField(blank=True, help_text="Para enviarle el desprendible.")
    direccion = models.CharField("Dirección de residencia", max_length=200, blank=True)
    telefono = models.CharField("Teléfono", max_length=40, blank=True)
    ciudad = models.CharField("Ciudad de residencia", max_length=80, blank=True)
    cargo = models.CharField(max_length=120, blank=True)
    funciones = models.TextField("Funciones del cargo (para el contrato)", blank=True)
    sede = models.ForeignKey("empresas.Sede", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                             help_text="Centro de costo.")
    contrato = models.CharField(max_length=3, choices=Contrato.choices, default=Contrato.INDEFINIDO)
    fecha_ingreso = models.DateField()
    fecha_retiro = models.DateField(null=True, blank=True)
    fecha_fin_contrato = models.DateField("Fin pactado (término fijo)", null=True, blank=True)
    obra_labor = models.CharField("Obra o labor contratada", max_length=250, blank=True)
    salario = models.DecimalField(max_digits=14, decimal_places=0)
    salario_integral = models.BooleanField(default=False, help_text="Mínimo 13 salarios mínimos; no causa cesantías ni prima.")
    clase_riesgo = models.CharField("Riesgo ARL", max_length=1, choices=Riesgo.choices, default=Riesgo.I)
    area = models.CharField("Área (cuenta del gasto)", max_length=3, choices=Area.choices, default=Area.ADMINISTRACION,
                            help_text="Define si la nómina va a gastos de administración, de ventas o al costo.")
    eps = models.CharField("EPS", max_length=80, blank=True)
    fondo_pension = models.CharField(max_length=80, blank=True)
    fondo_cesantias = models.CharField(max_length=80, blank=True)
    caja = models.CharField("Caja de compensación (otro departamento)", max_length=80, blank=True,
                            help_text="Vacío: la caja de la empresa (Nómina › Configuración).")
    pensionado = models.BooleanField(default=False, help_text="Ya pensionado: no cotiza pensión.")
    # Depuración de la retención en la fuente (procedimiento 1, art. 383 E.T.)
    dependientes = models.BooleanField("Tiene dependientes", default=False)
    medicina_prepagada = models.DecimalField("Medicina prepagada mensual", max_digits=12, decimal_places=0, default=0)
    intereses_vivienda = models.DecimalField("Intereses de vivienda mensuales", max_digits=12, decimal_places=0, default=0)
    aportes_voluntarios = models.DecimalField("Aportes voluntarios / AFC mensuales", max_digits=12, decimal_places=0, default=0)
    auxilio_extralegal = models.DecimalField("Auxilio extralegal mensual", max_digits=12, decimal_places=0, default=0,
                                             help_text="Alimentación, rodamiento, conectividad… pactado en el contrato.")
    auxilio_extralegal_concepto = models.CharField("Concepto del auxilio", max_length=80, blank=True)
    auxilio_extralegal_salarial = models.BooleanField(
        "El auxilio es salario", default=False,
        help_text="Sin marcar: pactado como no constitutivo de salario (art. 128 CST); cotiza solo lo que supere el 40 % (Ley 1393).")
    activo = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["apellidos", "nombres"]
        unique_together = [("empresa", "documento")]

    def __str__(self):
        return f"{self.nombre} ({self.documento})"

    @property
    def nombre(self):
        return f"{self.nombres} {self.apellidos}".strip()

    def clean(self):
        from .reglas import parametros

        if self.fecha_retiro and self.fecha_retiro < self.fecha_ingreso:
            raise ValidationError({"fecha_retiro": "No puede ser anterior al ingreso."})
        if self.salario is not None and self.fecha_ingreso:
            p = parametros(self.fecha_ingreso.year, falla=False)
            # Ley 2466 de 2025: el aprendiz en etapa lectiva recibe al menos el 75 % del mínimo; en la productiva, el 100 %
            minimo = p.salario_minimo * (Decimal("0.75") if self.contrato == self.Contrato.APRENDIZAJE else 1) if p else None
            if minimo and self.salario < minimo:
                raise ValidationError({"salario": f"Es menor que el mínimo legal ({miles(minimo)})."})
            if p and self.salario_integral and self.salario < p.salario_minimo * 13:
                raise ValidationError({"salario": "El salario integral es de al menos 13 salarios mínimos."})


class Periodo(models.Model):
    class Tipo(models.TextChoices):
        MENSUAL = "MEN", "Mensual"
        QUINCENAL = "QUI", "Quincenal"

    class Estado(models.TextChoices):
        BORRADOR = "BOR", "En preparación"
        LIQUIDADO = "LIQ", "Liquidado"
        APROBADO = "APR", "Aprobado y contabilizado"

    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.CASCADE, related_name="periodos_nomina")
    tipo = models.CharField(max_length=3, choices=Tipo.choices, default=Tipo.MENSUAL)
    desde = models.DateField()
    hasta = models.DateField()
    estado = models.CharField(max_length=3, choices=Estado.choices, default=Estado.BORRADOR)
    avisos = models.TextField(blank=True)
    liquidado = models.DateTimeField(null=True, blank=True)
    aprobado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    aprobado = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["-desde"]
        constraints = [models.UniqueConstraint(fields=["empresa", "desde", "hasta"], name="periodo_nomina_unico")]

    def __str__(self):
        return f"Nómina {self.desde:%d/%m/%Y} a {self.hasta:%d/%m/%Y}"


class Novedad(models.Model):
    class Tipo(models.TextChoices):
        HORA_EXTRA_DIURNA = "HED", "Hora extra diurna (25 %)"
        HORA_EXTRA_NOCTURNA = "HEN", "Hora extra nocturna (75 %)"
        RECARGO_NOCTURNO = "RN", "Recargo nocturno (35 %)"
        RECARGO_DOMINICAL = "RDD", "Recargo dominical o festivo diurno"
        RECARGO_DOMINICAL_NOCTURNO = "RDN", "Recargo dominical o festivo nocturno"
        EXTRA_DOMINICAL_DIURNA = "HEDD", "Hora extra dominical o festiva diurna"
        EXTRA_DOMINICAL_NOCTURNA = "HEND", "Hora extra dominical o festiva nocturna"
        INCAPACIDAD = "INC", "Incapacidad por enfermedad general (días)"
        LICENCIA_REMUNERADA = "LR", "Licencia remunerada (días)"
        LICENCIA_NO_REMUNERADA = "LNR", "Licencia no remunerada (días)"
        VACACIONES = "VAC", "Vacaciones disfrutadas (días)"
        BONIFICACION = "BON", "Bonificación salarial"
        NO_SALARIAL = "BNS", "Pago no salarial"
        DEDUCCION = "DED", "Deducción (préstamo, libranza, anticipo)"

    HORAS = ("HED", "HEN", "RN", "RDD", "RDN", "HEDD", "HEND")
    DIAS = ("INC", "LR", "LNR", "VAC")
    VALORES = ("BON", "BNS", "DED")

    periodo = models.ForeignKey(Periodo, on_delete=models.CASCADE, related_name="novedades")
    empleado = models.ForeignKey(Empleado, on_delete=models.CASCADE, related_name="novedades")
    tipo = models.CharField(max_length=4, choices=Tipo.choices)
    fecha = models.DateField(null=True, blank=True, help_text="Fecha de las horas: define la jornada y el recargo dominical vigentes.")
    cantidad = models.DecimalField("Horas o días", max_digits=8, decimal_places=2, default=0)
    valor = models.DecimalField(max_digits=14, decimal_places=0, default=0)
    descripcion = models.CharField(max_length=200, blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["periodo", "empleado", "tipo"]
        verbose_name_plural = "novedades"

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.empleado}"

    def clean(self):
        if self.tipo in self.HORAS + self.DIAS and self.cantidad <= 0:
            raise ValidationError({"cantidad": "Indique las horas o los días."})
        if self.tipo in self.VALORES and self.valor <= 0:
            raise ValidationError({"valor": "Indique el valor."})


class Liquidacion(models.Model):
    """Resultado por empleado en un periodo (se recalcula mientras el periodo no esté aprobado)."""

    periodo = models.ForeignKey(Periodo, on_delete=models.CASCADE, related_name="liquidaciones")
    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name="liquidaciones")
    dias = models.DecimalField(max_digits=5, decimal_places=2)
    ibc = models.DecimalField("Ingreso base de cotización", max_digits=14, decimal_places=0)
    devengado = models.DecimalField(max_digits=14, decimal_places=0)
    deducido = models.DecimalField(max_digits=14, decimal_places=0)
    neto = models.DecimalField(max_digits=14, decimal_places=0)
    aportes = models.DecimalField("Aportes del empleador", max_digits=14, decimal_places=0)
    provisiones = models.DecimalField(max_digits=14, decimal_places=0)

    class Meta:
        unique_together = [("periodo", "empleado")]
        ordering = ["periodo", "empleado"]
        verbose_name = "liquidación"
        verbose_name_plural = "liquidaciones"

    @property
    def costo(self):
        return self.devengado + self.aportes + self.provisiones


class LineaLiquidacion(models.Model):
    class Clase(models.TextChoices):
        DEVENGO = "DEV", "Devengo"
        DEDUCCION = "DED", "Deducción"
        APORTE = "APO", "Aporte del empleador"
        PROVISION = "PRO", "Provisión de prestaciones"

    liquidacion = models.ForeignKey(Liquidacion, on_delete=models.CASCADE, related_name="lineas")
    orden = models.PositiveSmallIntegerField(default=0)
    clase = models.CharField(max_length=3, choices=Clase.choices)
    concepto = models.CharField(max_length=3, choices=Concepto.choices)
    descripcion = models.CharField(max_length=200)
    cantidad = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    base = models.DecimalField(max_digits=14, decimal_places=0, null=True, blank=True)
    valor = models.DecimalField(max_digits=14, decimal_places=0)

    class Meta:
        ordering = ["liquidacion", "orden"]


class MovimientoNomina(models.Model):
    """Asiento contable del periodo aprobado."""

    periodo = models.ForeignKey(Periodo, on_delete=models.CASCADE, related_name="movimientos")
    orden = models.PositiveSmallIntegerField(default=0)
    cuenta = models.ForeignKey("empresas.CuentaPUC", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    concepto = models.CharField(max_length=3, choices=Concepto.choices)
    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    descripcion = models.CharField(max_length=200)
    debito = models.DecimalField(max_digits=16, decimal_places=0, default=0)
    credito = models.DecimalField(max_digits=16, decimal_places=0, default=0)

    class Meta:
        ordering = ["periodo", "orden"]
