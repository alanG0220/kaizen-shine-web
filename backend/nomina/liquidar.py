"""
Motor de liquidación de nómina.

Calcula por empleado: devengos (salario, horas extras y recargos, incapacidades, licencias, vacaciones,
bonificaciones, auxilio de transporte), deducciones (salud, pensión, Fondo de Solidaridad, retención
en la fuente por el procedimiento 1 y otras), aportes del empleador y provisiones de prestaciones.
Con todo arma el asiento del periodo.
"""
import calendar
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from . import reglas as R
from .models import (CERO, Concepto, miles, CuentaNomina, Empleado, Liquidacion, LineaLiquidacion, MovimientoNomina,
                     Novedad, Periodo)
from .reglas import pesos

C = Concepto
Clase = LineaLiquidacion.Clase


class ErrorNomina(Exception):
    pass


# --------------------------------------------------------------------------- días comerciales (mes de 30)
def _dia(d):
    ultimo = calendar.monthrange(d.year, d.month)[1]
    return 30 if d.day == ultimo else min(d.day, 30)


def dias_entre(a, b):
    """Días comerciales entre a y b, ambos incluidos (cada mes cuenta 30)."""
    if b < a:
        return 0
    return (b.year - a.year) * 360 + (b.month - a.month) * 30 + _dia(b) - _dia(a) + 1


def num(d):
    """Decimal legible en español: 0.90 → «0,9»; 1.25 → «1,25»."""
    return f"{Decimal(d).normalize():f}".replace(".", ",")


def _fin_de_mes(d):
    return d.day == calendar.monthrange(d.year, d.month)[1]


@dataclass
class Resultado:
    empleado: Empleado
    dias: Decimal
    lineas: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    ibc: Decimal = CERO

    def agregar(self, clase, concepto, descripcion, valor, cantidad=None, base=None):
        valor = pesos(valor)
        if valor:
            self.lineas.append(dict(clase=clase, concepto=concepto, descripcion=descripcion, valor=valor,
                                    cantidad=cantidad, base=None if base is None else pesos(base)))
        return valor

    def total(self, clase):
        return sum((l["valor"] for l in self.lineas if l["clase"] == clase), CERO)


def liquidar_empleado(e: Empleado, periodo: Periodo, novedades, p, acumulado_mes=None):
    """
    Liquida un empleado. p = ParametroAnual del año del periodo. acumulado_mes: lo ya pagado en la
    primera quincena del mismo mes {ingreso, incr, retencion} para la retención de la segunda.
    """
    desde, hasta = max(periodo.desde, e.fecha_ingreso), min(periodo.hasta, e.fecha_retiro or periodo.hasta)
    activos = Decimal(min(dias_entre(desde, hasta), 30 if periodo.tipo == Periodo.Tipo.MENSUAL else 15))
    r = Resultado(e, activos)
    if activos <= 0:
        return r
    smmlv, at, uvt = p.salario_minimo, p.auxilio_transporte, p.uvt
    diario = e.salario / 30
    # Aprendiz en etapa lectiva (Ley 2466 de 2025): la empresa paga salud y ARL completas; no hay deducciones ni
    # prestaciones. En la etapa productiva cotiza y causa prestaciones como cualquier trabajador.
    aprendiz = e.contrato == Empleado.Contrato.APRENDIZAJE
    dias = {t: sum((n.cantidad for n in novedades if n.tipo == t), CERO) for t in Novedad.DIAS}
    ausente = sum(dias.values(), CERO)
    if ausente > activos:
        r.avisos.append(f"{e.nombre}: las incapacidades, licencias y vacaciones ({ausente} días) superan los días del periodo.")
    trabajados = max(activos - ausente, CERO)
    remunerados = activos - min(dias["LNR"], activos)  # todos menos la licencia no remunerada

    # ---------------------------------------------------------------- devengos
    D = Clase.DEVENGO
    salariales = r.agregar(D, C.SALARIO, "Apoyo de sostenimiento" if e.contrato in ("APR", "APP") else "Salario básico",
                           diario * trabajados, trabajados, e.salario)
    salariales += r.agregar(D, C.SALARIO, "Licencia remunerada", diario * dias["LR"], dias["LR"])
    salariales += r.agregar(D, C.VACACIONES_PAGADAS, "Vacaciones disfrutadas", diario * dias["VAC"], dias["VAC"])
    incapacidad = r.agregar(D, C.INCAPACIDAD, "Incapacidad enfermedad general (66,67 %)",
                            max(diario * 2 / 3, smmlv / 30) * dias["INC"], dias["INC"])
    salariales += incapacidad
    extras = CERO
    for n in novedades:
        if n.tipo in Novedad.HORAS:
            fecha = n.fecha or periodo.hasta
            hora = e.salario / R.horas_mes(fecha)
            factor = R.factor_hora(n.tipo, fecha)
            extras += r.agregar(D, C.EXTRAS, f"{n.get_tipo_display()} × {num(factor)}", hora * factor * n.cantidad,
                                n.cantidad, hora)
    salariales += extras
    bonos = sum((n.valor for n in novedades if n.tipo == "BON"), CERO)
    salariales += r.agregar(D, C.BONIFICACION, "Bonificación salarial", bonos)
    no_salariales = r.agregar(D, C.BONIFICACION, "Pagos no salariales",
                              sum((n.valor for n in novedades if n.tipo == "BNS"), CERO))
    extralegal = CERO
    if e.auxilio_extralegal:
        nombre_aux = e.auxilio_extralegal_concepto or "Auxilio extralegal"
        extralegal = r.agregar(D, C.AUXILIO_EXTRALEGAL, f"{nombre_aux}{'' if e.auxilio_extralegal_salarial else ' (no salarial)'}",
                               e.auxilio_extralegal / 30 * trabajados, trabajados, e.auxilio_extralegal)
        if e.auxilio_extralegal_salarial:
            salariales += extralegal
        else:
            no_salariales += extralegal
    auxilio = CERO
    if not e.salario_integral and e.salario <= 2 * smmlv:
        auxilio = r.agregar(D, C.AUXILIO, "Auxilio de transporte", at / 30 * trabajados, trabajados, at)

    # ---------------------------------------------------------------- IBC
    ibc = salariales * (Decimal("0.7") if e.salario_integral else 1)
    total_rem = salariales + no_salariales
    if no_salariales > total_rem * Decimal("0.4"):  # Ley 1393 de 2010: el exceso sobre el 40 % cotiza
        exceso = no_salariales - total_rem * Decimal("0.4")
        ibc += exceso
        r.avisos.append(f"{e.nombre}: los pagos no salariales superan el 40 %; el exceso ({miles(pesos(exceso))}) cotiza.")
    ibc = min(max(ibc, smmlv / 30 * remunerados), smmlv * 25)
    ibc = pesos(ibc)
    r.ibc = ibc
    mensual = ibc * 30 / activos  # para comparar con topes en salarios mínimos

    # ---------------------------------------------------------------- deducciones
    X = Clase.DEDUCCION
    salud = pension = fsp = CERO
    if not aprendiz:
        salud = r.agregar(X, C.SALUD_POR_PAGAR, "Salud (4 %)", ibc * Decimal("0.04"), base=ibc)
        if not e.pensionado:
            pension = r.agregar(X, C.PENSION_POR_PAGAR, "Pensión (4 %)", ibc * Decimal("0.04"), base=ibc)
            tarifa = R.fondo_solidaridad(mensual, smmlv)
            fsp = r.agregar(X, C.PENSION_POR_PAGAR, f"Fondo de Solidaridad Pensional ({num(tarifa * 100)} %)", ibc * tarifa, base=ibc)
    for n in novedades:
        if n.tipo == "DED":
            r.agregar(X, C.OTRAS_DEDUCCIONES, n.descripcion or "Deducción", n.valor)

    # Retención en la fuente, procedimiento 1: sobre los pagos del mes
    ingreso = salariales + no_salariales + auxilio
    incr = salud + pension + fsp
    previa = CERO
    if periodo.tipo == Periodo.Tipo.QUINCENAL and not _fin_de_mes(periodo.hasta):
        pass  # se calcula en la segunda quincena con lo de todo el mes
    else:
        if acumulado_mes:
            ingreso += acumulado_mes["ingreso"]
            incr += acumulado_mes["incr"]
            previa = acumulado_mes["retencion"]
        base = base_retencion(e, ingreso, incr, uvt)
        r.agregar(X, C.RETENCION, "Retención en la fuente (procedimiento 1)", max(R.retencion_383(base, uvt) - previa, CERO),
                  base=base)

    # ---------------------------------------------------------------- aportes del empleador
    A = Clase.APORTE
    sin_incapacidad = max(ibc - (incapacidad * (Decimal("0.7") if e.salario_integral else 1)), CERO)
    exonerada = getattr(getattr(e.empresa, "config_nomina", None), "exonerada_aportes", True) and mensual < smmlv * 10
    if aprendiz:
        r.agregar(A, C.SALUD_EMPLEADOR, "Salud aprendiz (12,5 %)", smmlv / 30 * remunerados * Decimal("0.125"))
        r.agregar(A, C.ARL, f"ARL clase {e.clase_riesgo}", smmlv / 30 * remunerados * R.ARL[e.clase_riesgo])
    else:
        if not exonerada:
            r.agregar(A, C.SALUD_EMPLEADOR, "Salud empleador (8,5 %)", ibc * Decimal("0.085"), base=ibc)
        if not e.pensionado:
            r.agregar(A, C.PENSION_EMPLEADOR, "Pensión empleador (12 %)", ibc * Decimal("0.12"), base=ibc)
        r.agregar(A, C.ARL, f"ARL clase {e.clase_riesgo} ({num(R.ARL[e.clase_riesgo] * 100)} %)", sin_incapacidad * R.ARL[e.clase_riesgo],
                  base=sin_incapacidad)
        r.agregar(A, C.CAJA, "Caja de compensación (4 %)", sin_incapacidad * Decimal("0.04"), base=sin_incapacidad)
        if not exonerada:
            r.agregar(A, C.ICBF, "ICBF (3 %)", sin_incapacidad * Decimal("0.03"), base=sin_incapacidad)
            r.agregar(A, C.SENA, "SENA (2 %)", sin_incapacidad * Decimal("0.02"), base=sin_incapacidad)

    # ---------------------------------------------------------------- provisiones
    if not aprendiz:
        P = Clase.PROVISION
        base_vac = diario * remunerados
        if not e.salario_integral:
            base_prest = base_vac + extras + bonos + auxilio + (extralegal if e.auxilio_extralegal_salarial else CERO)
            ces = r.agregar(P, C.CESANTIAS, "Cesantías (8,33 %)", base_prest / 12, base=base_prest)
            r.agregar(P, C.INTERESES, "Intereses sobre cesantías (12 % anual)", ces * Decimal("0.12"), base=ces)
            r.agregar(P, C.PRIMA, "Prima de servicios (8,33 %)", base_prest / 12, base=base_prest)
        r.agregar(P, C.VACACIONES, "Vacaciones (4,17 %)", base_vac / 24, base=base_vac)
    return r


def base_retencion(e, ingreso, incr, uvt):
    """Depuración del art. 388 E.T.: ingresos no gravados, deducciones y rentas exentas con sus topes."""
    neto = ingreso - incr
    deducciones = CERO
    if e.dependientes:
        deducciones += min(ingreso * Decimal("0.10"), 32 * uvt)
    deducciones += min(e.medicina_prepagada, 16 * uvt) + min(e.intereses_vivienda, 100 * uvt)
    voluntarios = min(e.aportes_voluntarios, ingreso * Decimal("0.30"))
    subtotal = max(neto - deducciones - voluntarios, CERO)
    exenta = min(subtotal * Decimal("0.25"), Decimal(790) / 12 * uvt)
    beneficios = min(deducciones + voluntarios + exenta, neto * Decimal("0.40"), Decimal(1340) / 12 * uvt)
    return pesos(max(neto - beneficios, CERO))


# --------------------------------------------------------------------------- periodo
@transaction.atomic
def liquidar(periodo: Periodo):
    """(Re)liquida todos los empleados activos en el periodo. Devuelve la lista de avisos."""
    periodo = Periodo.objects.select_for_update().get(pk=periodo.pk)
    if periodo.estado == Periodo.Estado.APROBADO:
        raise ErrorNomina("El periodo ya está aprobado y contabilizado: no se puede volver a liquidar.")
    p = R.parametros(periodo.hasta.year)
    empleados = Empleado.objects.filter(empresa=periodo.empresa, fecha_ingreso__lte=periodo.hasta).exclude(
        fecha_retiro__lt=periodo.desde).select_related("empresa__config_nomina")
    novedades = {}
    for n in periodo.novedades.all():
        novedades.setdefault(n.empleado_id, []).append(n)
    periodo.liquidaciones.all().delete()
    avisos = []
    for e in empleados:
        acumulado = _primera_quincena(periodo, e) if periodo.tipo == Periodo.Tipo.QUINCENAL else None
        r = liquidar_empleado(e, periodo, novedades.get(e.id, []), p, acumulado)
        avisos += r.avisos
        if r.dias <= 0:
            continue
        dev, ded = r.total(Clase.DEVENGO), r.total(Clase.DEDUCCION)
        if dev - ded < 0:
            avisos.append(f"{e.nombre}: las deducciones superan lo devengado.")
        liq = Liquidacion.objects.create(periodo=periodo, empleado=e, dias=r.dias, ibc=r.ibc, devengado=dev, deducido=ded,
                                         neto=dev - ded, aportes=r.total(Clase.APORTE), provisiones=r.total(Clase.PROVISION))
        LineaLiquidacion.objects.bulk_create([LineaLiquidacion(liquidacion=liq, orden=i, **l) for i, l in enumerate(r.lineas)])
    sin_empleado = periodo.novedades.exclude(empleado__in=empleados).count()
    if sin_empleado:
        avisos.append(f"{sin_empleado} novedades son de empleados que no estaban vinculados en el periodo.")
    periodo.estado, periodo.liquidado, periodo.avisos = Periodo.Estado.LIQUIDADO, timezone.now(), "\n".join(avisos)
    periodo.save()
    return avisos


def _primera_quincena(periodo, e):
    if not _fin_de_mes(periodo.hasta):
        return None
    anterior = Liquidacion.objects.filter(
        empleado=e, periodo__empresa=periodo.empresa, periodo__tipo=Periodo.Tipo.QUINCENAL,
        periodo__hasta__year=periodo.hasta.year, periodo__hasta__month=periodo.hasta.month,
        periodo__hasta__lt=periodo.hasta).first()
    if anterior is None:
        return None
    lineas = list(anterior.lineas.all())
    return {"ingreso": anterior.devengado,
            "incr": sum((l.valor for l in lineas if l.concepto in (C.SALUD_POR_PAGAR, C.PENSION_POR_PAGAR)), CERO),
            "retencion": sum((l.valor for l in lineas if l.concepto == C.RETENCION), CERO)}


CONTRAPARTIDA = {C.SALUD_EMPLEADOR: C.SALUD_POR_PAGAR, C.PENSION_EMPLEADOR: C.PENSION_POR_PAGAR, C.ARL: C.ARL_POR_PAGAR,
                 C.CAJA: C.PARAFISCALES_POR_PAGAR, C.ICBF: C.PARAFISCALES_POR_PAGAR, C.SENA: C.PARAFISCALES_POR_PAGAR,
                 C.CESANTIAS: C.CESANTIAS_POR_PAGAR, C.INTERESES: C.INTERESES_POR_PAGAR, C.PRIMA: C.PRIMA_POR_PAGAR,
                 C.VACACIONES: C.VACACIONES_POR_PAGAR}


# ---------------------------------------------------------------------------------------- cuentas automáticas
# Gasto: cuenta del área del empleado + subcuenta del concepto (PUC, Decreto 2650). No se configuran a mano.
BASE_AREA = {"ADM": "5105", "VEN": "5205", "COS": "7205"}
SUBCUENTA_GASTO = {"SAL": "06", "EXT": "15", "AUX": "27", "AEX": "45", "INC": "24", "VAP": "39", "BON": "48", "CES": "30", "INT": "33",
                   "PRI": "36", "VAC": "39", "SAE": "69", "PEE": "70", "ARL": "68", "CCF": "72", "ICB": "75", "SEN": "78"}
NOMBRE_SUBCUENTA = {"03": "Salario integral", "06": "Sueldos", "15": "Horas extras y recargos", "24": "Incapacidades",
                    "27": "Auxilio de transporte", "30": "Cesantías", "33": "Intereses sobre cesantías", "36": "Prima de servicios",
                    "39": "Vacaciones", "45": "Auxilios", "48": "Bonificaciones", "68": "Aportes a riesgos laborales", "69": "Aportes a salud",
                    "70": "Aportes a fondos de pensión", "72": "Aportes cajas de compensación familiar", "75": "Aportes ICBF",
                    "78": "SENA"}
NOMBRE_CUENTA = {"7205": "Mano de obra directa · sueldos y prestaciones", "2505": "Salarios por pagar"}
# Pasivo: subcuenta fija; las de fondos y entidades llevan una auxiliar por entidad (la crea Kaizen).
PASIVO = {"SPP": "250505", "SAP": "237005", "PEP": "238030", "ARP": "237006", "PAP": "237010", "RET": "236505",
          "ODE": "237095", "CEP": "251010", "INP": "251505", "PRP": "252005", "VCP": "252505"}
NOMBRE_PASIVO = {"250505": "Salarios por pagar", "237005": "Aportes a EPS", "238030": "Fondos de cesantías y/o pensiones",
                 "237006": "Aportes a ARL", "237010": "Aportes parafiscales", "236505": "Retención en la fuente salarios",
                 "237095": "Otras retenciones y aportes de nómina", "251010": "Cesantías consolidadas (Ley 50 de 1990)",
                 "251505": "Intereses sobre cesantías", "252005": "Prima de servicios", "252505": "Vacaciones consolidadas"}


def _entidad(concepto, empleado, config, origen=None):
    """Entidad de la auxiliar del pasivo (None si la subcuenta no se divide por entidad)."""
    if concepto == C.SALUD_POR_PAGAR:
        return ("EPS", empleado.eps)
    if concepto == C.PENSION_POR_PAGAR:
        return ("fondo de pensión", empleado.fondo_pension)
    if concepto == C.ARL_POR_PAGAR:
        return ("ARL de la empresa", config.arl if config else "")
    if concepto == C.CESANTIAS_POR_PAGAR:
        return ("fondo de cesantías", empleado.fondo_cesantias)
    if concepto == C.PARAFISCALES_POR_PAGAR:
        if origen == C.ICBF:
            return ("ICBF", "ICBF")
        if origen == C.SENA:
            return ("SENA", "SENA")
        return ("caja de compensación", empleado.caja or (config.caja if config else ""))
    return None


class _Cuentas:
    """Ubica (y al aprobar, crea) las cuentas de movimiento de la nómina en el PUC de la empresa."""

    def __init__(self, empresa, crear):
        from empresas.models import CuentaPUC

        self.empresa, self.crear, self.M = empresa, crear, CuentaPUC
        self.cache = {}
        self.faltan = set()

    def subcuenta(self, codigo, nombre):
        """(cuenta de movimiento o None, etiqueta). Si la subcuenta tiene auxiliares, la primera activa."""
        if codigo in self.cache:
            return self.cache[codigo]
        c = self.M.objects.filter(empresa=self.empresa, codigo=codigo).first()
        if c is None:
            padre = self.M.objects.filter(empresa=self.empresa, codigo=codigo[:4]).first()
            grupo = self.M.objects.filter(empresa=self.empresa, codigo=codigo[:2]).exists()
            if padre is None and not grupo:
                self.faltan.add(f"la cuenta {codigo[:4]} en el plan de cuentas")
                return None, f"{codigo} (falta la cuenta {codigo[:4]})"
            if not self.crear:
                return None, f"{codigo} {nombre} (se crea al aprobar)"
            if padre is None:  # p. ej. 7205: el PUC trae el grupo 72 (mano de obra directa) sin cuentas
                padre = self.M.objects.create(empresa=self.empresa, codigo=codigo[:4], nombre=NOMBRE_CUENTA.get(codigo[:4], codigo[:4]),
                                              movimiento=False, activa=True)
            c = self.M.objects.create(empresa=self.empresa, codigo=codigo, nombre=nombre, movimiento=True, activa=True)
            if padre.movimiento:
                padre.movimiento = False
                padre.save(update_fields=["movimiento"])
        if not c.movimiento:
            aux = self.M.objects.filter(empresa=self.empresa, codigo__startswith=codigo, codigo__regex=r"^\d{8}$",
                                        activa=True).order_by("codigo").first()
            c = aux or c
        self.cache[codigo] = (c, str(c))
        return self.cache[codigo]

    def auxiliar(self, codigo, entidad):
        """Auxiliar fija de la entidad (catálogo de nomina/entidades.py). None si la entidad no se reconoce."""
        from . import entidades as E

        r = E.codigo(codigo, entidad)
        if r is None:
            return None
        cod, oficial = r
        if cod in self.cache:
            return self.cache[cod]
        c = self.M.objects.filter(empresa=self.empresa, codigo=cod).first()
        if c is None and self.crear and self.M.objects.filter(empresa=self.empresa, codigo=codigo).exists():
            E.crear_auxiliares(self.empresa.pk, self.M)
            c = self.M.objects.filter(empresa=self.empresa, codigo=cod).first()
        if c is None and not self.M.objects.filter(empresa=self.empresa, codigo=codigo).exists():
            self.faltan.add(f"la cuenta {codigo} en el plan de cuentas")
        self.cache[cod] = (c, str(c) if c else f"{cod} {oficial} (se crea al aprobar)")
        return self.cache[cod]


def asiento(periodo, crear=False):
    """
    Movimientos del periodo (sin guardar) y lo que falta para aprobarlo.
    Gasto: 5105 / 5205 / 7205 según el área del empleado y la subcuenta del concepto.
    Pasivo: subcuenta fija; EPS, pensión, ARL, caja, ICBF, SENA y cesantías en una auxiliar por entidad.
    """
    from .models import ConfiguracionNomina

    config = ConfiguracionNomina.objects.filter(empresa=periodo.empresa).first()
    cuentas = _Cuentas(periodo.empresa, crear)
    faltan = set()
    agrupados = {}  # (clave de cuenta, concepto, empleado) -> [cuenta, etiqueta, descripcion, debito, credito]

    def poner(concepto, cuenta, etiqueta, descripcion, debito=CERO, credito=CERO, empleado=None):
        k = (etiqueta, concepto, empleado.pk if empleado else None)
        fila = agrupados.setdefault(k, [cuenta, etiqueta, descripcion, CERO, CERO, empleado, concepto])
        fila[3] += debito
        fila[4] += credito

    def gasto(concepto, emp, valor):
        sub = SUBCUENTA_GASTO[concepto]
        if concepto == C.SALARIO and emp.salario_integral:
            sub = "03"
        codigo = BASE_AREA.get(emp.area, "5105") + sub
        c, etiqueta = cuentas.subcuenta(codigo, NOMBRE_SUBCUENTA.get(sub, Concepto(concepto).label))
        poner(concepto, c, etiqueta, Concepto(concepto).label, debito=valor)

    def pasivo(concepto, emp, valor, origen=None):
        codigo = PASIVO[concepto]
        ent = _entidad(concepto, emp, config, origen)
        if ent is None:
            c, etiqueta = cuentas.subcuenta(codigo, NOMBRE_PASIVO[codigo])
            descripcion = Concepto(concepto).label
        else:
            que, nombre = ent
            if not (nombre or "").strip():
                faltan.add(f"{que} de {emp.nombre}" if "empresa" not in que else que)
                c, etiqueta = None, f"{codigo} (falta {que})"
            elif (r := cuentas.auxiliar(codigo, nombre)) is None:
                faltan.add(f"{que} «{nombre}» de {emp.nombre} no está en la lista oficial (corrija el nombre)"
                           if "empresa" not in que else f"{que} «{nombre}» no está en la lista oficial")
                c, etiqueta = None, f"{codigo} ({nombre} no reconocida)"
            else:
                c, etiqueta = r
            descripcion = f"{Concepto(concepto).label} · {nombre}" if nombre else Concepto(concepto).label
        poner(concepto, c, etiqueta, descripcion, credito=valor,
              empleado=emp if concepto == C.SALARIOS_POR_PAGAR else None)

    for liq in periodo.liquidaciones.select_related("empleado").prefetch_related("lineas"):
        emp = liq.empleado
        for l in liq.lineas.all():
            if l.clase == Clase.DEVENGO:
                gasto(l.concepto, emp, l.valor)
            elif l.clase == Clase.DEDUCCION:
                pasivo(l.concepto, emp, l.valor)
            else:
                gasto(l.concepto, emp, l.valor)
                pasivo(CONTRAPARTIDA[l.concepto], emp, l.valor, origen=l.concepto)
        if liq.neto:
            c, etiqueta = cuentas.subcuenta(PASIVO["SPP"], NOMBRE_PASIVO["250505"])
            poner(C.SALARIOS_POR_PAGAR, c, etiqueta, f"Neto a pagar {emp.nombre}", credito=liq.neto, empleado=emp)
    movs = []
    for cuenta, etiqueta, descripcion, debito, credito, empleado, concepto in agrupados.values():
        m = MovimientoNomina(periodo=periodo, orden=len(movs), concepto=concepto, cuenta=cuenta, empleado=empleado,
                             descripcion=descripcion[:200], debito=debito, credito=credito)
        m.etiqueta = etiqueta
        movs.append(m)
    movs.sort(key=lambda m: (m.credito > 0, m.etiqueta))
    for i, m in enumerate(movs):
        m.orden = i
    return movs, sorted(faltan | cuentas.faltan)


@transaction.atomic
def aprobar(periodo, usuario):
    periodo = Periodo.objects.select_for_update().get(pk=periodo.pk)
    if periodo.estado != Periodo.Estado.LIQUIDADO:
        raise ErrorNomina("Liquide el periodo antes de aprobarlo." if periodo.estado == Periodo.Estado.BORRADOR
                          else "El periodo ya está aprobado.")
    movs, faltan = asiento(periodo, crear=True)
    if faltan:
        raise ErrorNomina("Falta definir: " + ", ".join(faltan) + ". Complete la ficha del empleado o Nómina › Configuración.")
    debito, credito = sum(m.debito for m in movs), sum(m.credito for m in movs)
    if debito != credito:  # no debería pasar: cada línea tiene su contrapartida
        raise ErrorNomina(f"El asiento no cuadra (débitos {miles(debito)}, créditos {miles(credito)}).")
    MovimientoNomina.objects.bulk_create(movs)
    from contabilidad.origenes import publicar

    publicar(f"nomina.periodo:{periodo.pk}", usuario)
    periodo.estado, periodo.aprobado, periodo.aprobado_por = Periodo.Estado.APROBADO, timezone.now(), usuario
    periodo.save()
    return movs


def sugerir_cuentas(empresa):
    """Asigna a cada concepto sin cuenta la cuenta habitual del PUC si la empresa la tiene creada."""
    from empresas.models import CuentaPUC

    from .models import CUENTA_SUGERIDA

    ya = set(CuentaNomina.objects.filter(empresa=empresa).values_list("concepto", flat=True))
    por_codigo = {c.codigo: c for c in CuentaPUC.objects.filter(empresa=empresa, codigo__in=CUENTA_SUGERIDA.values())}
    nuevas = [CuentaNomina(empresa=empresa, concepto=k, cuenta=por_codigo[v])
              for k, v in CUENTA_SUGERIDA.items() if k not in ya and v in por_codigo]
    CuentaNomina.objects.bulk_create(nuevas)
    return len(nuevas)
