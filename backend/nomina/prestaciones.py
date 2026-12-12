"""
Prestaciones sociales, libro de vacaciones y liquidación del contrato de trabajo (CST).

- Prima de servicios (art. 306): base × días del semestre / 360. Se paga a más tardar el 30 de junio y el 20 de diciembre.
- Cesantías (art. 249): base × días del año / 360; se consignan al fondo antes del 14 de febrero.
- Intereses sobre cesantías (Ley 52 de 1975): cesantías × días × 12 % / 360; se pagan al trabajador en enero.
- Vacaciones (art. 186): 15 días hábiles por año; se llevan en días causados, disfrutados y pendientes.
- Base: salario actual + auxilio de transporte (si devenga hasta 2 SMMLV) + promedio mensual de lo variable salarial
  (horas extras, recargos, bonificaciones salariales) del periodo. Las vacaciones se liquidan solo con el salario.
- La licencia no remunerada no suma días. El salario integral no causa prima ni cesantías (art. 132).
- Indemnización sin justa causa (art. 64): indefinido < 10 SMMLV: 30 días el primer año y 20 por cada año siguiente
  (proporcional); ≥ 10 SMMLV: 20 y 15. Término fijo: salarios del tiempo que falta. Obra o labor: el tiempo que falta,
  mínimo 15 días.
Los días se cuentan en año comercial de 360 (mes de 30), como la nómina.
"""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Sum

from . import reglas as R
from .liquidar import dias_entre
from .models import Concepto, Empleado, LineaLiquidacion, Novedad, Periodo

CERO = Decimal("0")
MOTIVOS = {"REN": "Renuncia voluntaria", "SJC": "Despido sin justa causa", "JC": "Despido con justa causa",
           "PLA": "Terminación del plazo pactado", "OBR": "Terminación de la obra o labor", "MUT": "Mutuo acuerdo",
           "PRU": "Terminación en periodo de prueba"}


class ErrorPrestaciones(Exception):
    pass


def _peso(v):
    return Decimal(v).quantize(Decimal("1"), ROUND_HALF_UP)


def _dias_novedad(e, tipo, desde, hasta):
    return (Novedad.objects.filter(empleado=e, tipo=tipo, periodo__desde__lte=hasta, periodo__hasta__gte=desde)
            .aggregate(t=Sum("cantidad"))["t"] or CERO)


def dias_laborados(e, desde, hasta):
    """Días comerciales entre desde y hasta (sin antes del ingreso ni después del retiro), menos licencias no remuneradas."""
    ini = max(desde, e.fecha_ingreso)
    fin = min(hasta, e.fecha_retiro) if e.fecha_retiro else hasta
    if fin < ini:
        return 0
    return max(dias_entre(ini, fin) - int(_dias_novedad(e, "LNR", ini, fin)), 0)


def base(e: Empleado, desde, hasta, con_variable=True):
    """(base mensual, detalle) para prima y cesantías."""
    p = R.parametros(hasta.year)
    auxilio = p.auxilio_transporte if (not e.salario_integral and e.salario <= 2 * p.salario_minimo) else CERO
    variable = CERO
    if con_variable:
        lineas = LineaLiquidacion.objects.filter(
            liquidacion__empleado=e, liquidacion__periodo__desde__gte=desde, liquidacion__periodo__hasta__lte=hasta,
            clase=LineaLiquidacion.Clase.DEVENGO, concepto__in=[Concepto.EXTRAS, Concepto.BONIFICACION])
        lineas = lineas.exclude(descripcion__startswith="Pagos no salariales")
        total = lineas.aggregate(t=Sum("valor"))["t"] or CERO
        meses = Decimal(max(dias_laborados(e, desde, hasta), 1)) / 30
        variable = _peso(total / meses) if total else CERO
    return e.salario + auxilio + variable, {"salario": e.salario, "auxilio_transporte": auxilio, "promedio_variable": variable}


def prima(e, hasta):
    desde = date(hasta.year, 1 if hasta.month <= 6 else 7, 1)
    dias = dias_laborados(e, desde, hasta)
    if e.salario_integral or e.contrato in ("APR", "APP") or not dias:
        return {"dias": dias, "base": CERO, "valor": CERO, "desde": desde}
    b, det = base(e, desde, hasta)
    return {"dias": dias, "base": b, "detalle": det, "valor": _peso(b * dias / 360), "desde": desde}


def cesantias(e, hasta):
    desde = date(hasta.year, 1, 1)
    dias = dias_laborados(e, desde, hasta)
    if e.salario_integral or e.contrato in ("APR", "APP") or not dias:
        return {"dias": dias, "base": CERO, "valor": CERO, "intereses": CERO, "desde": desde}
    b, det = base(e, desde, hasta)
    valor = _peso(b * dias / 360)
    return {"dias": dias, "base": b, "detalle": det, "valor": valor, "intereses": _peso(valor * dias * Decimal("0.12") / 360),
            "desde": desde}


def vacaciones(e, hasta):
    """Libro de vacaciones del empleado al corte: causados, disfrutados, pendientes y su valor."""
    trabajados = dias_laborados(e, e.fecha_ingreso, hasta)
    causados = (Decimal(trabajados) * 15 / 360).quantize(Decimal("0.01"))
    disfrutados = _dias_novedad(e, "VAC", e.fecha_ingreso, hasta)
    pendientes = causados - disfrutados
    salario = Decimal(e.salario) * (Decimal("0.7") if e.salario_integral else 1)
    return {"dias_trabajados": trabajados, "causados": causados, "disfrutados": disfrutados, "pendientes": pendientes,
            "periodos_completos": trabajados // 360, "valor_pendiente": _peso(salario / 30 * pendientes) if pendientes > 0 else CERO,
            "alerta": pendientes >= 30}


def indemnizacion(e, retiro, motivo):
    if motivo != "SJC":
        return CERO, ""
    p = R.parametros(retiro.year)
    diario = Decimal(e.salario) / 30
    if e.contrato == "FIJ":
        if not e.fecha_fin_contrato or e.fecha_fin_contrato <= retiro:
            return CERO, "Término fijo vencido: no hay tiempo faltante."
        dias = dias_entre(retiro, e.fecha_fin_contrato) - 1
        return _peso(diario * dias), f"Salarios del tiempo que falta para el plazo pactado ({dias} días, art. 64 CST)."
    if e.contrato == "OBR":
        return _peso(diario * 15), "Obra o labor: mínimo 15 días de salario (art. 64 CST). Ajuste si falta más tiempo para terminarla."
    anios = Decimal(dias_entre(e.fecha_ingreso, retiro)) / 360
    primero, siguientes = (30, 20) if e.salario < 10 * p.salario_minimo else (20, 15)
    dias = Decimal(primero) + max(anios - 1, CERO) * siguientes
    return _peso(diario * dias), (f"Contrato indefinido, {anios.quantize(Decimal('0.01'))} años: {primero} días el primer año y "
                                  f"{siguientes} por cada año siguiente ({dias.quantize(Decimal('0.01'))} días, art. 64 CST).")


def liquidar_contrato(e: Empleado, retiro: date, motivo: str, dias_salario=0, vacaciones_compensar=True):
    """Liquidación final: salario pendiente, prima, cesantías e intereses, vacaciones e indemnización."""
    if motivo not in MOTIVOS:
        raise ErrorPrestaciones("Elija el motivo de terminación.")
    if retiro < e.fecha_ingreso:
        raise ErrorPrestaciones("La fecha de retiro es anterior al ingreso.")
    original = e.fecha_retiro
    e.fecha_retiro = retiro
    try:
        p = R.parametros(retiro.year)
        lineas = []
        if dias_salario:
            lineas.append(("Salario pendiente", int(dias_salario), _peso(Decimal(e.salario) / 30 * int(dias_salario))))
            if not e.salario_integral and e.salario <= 2 * p.salario_minimo:
                lineas.append(("Auxilio de transporte pendiente", int(dias_salario), _peso(p.auxilio_transporte / 30 * int(dias_salario))))
        pr, ce = prima(e, retiro), cesantias(e, retiro)
        if pr["valor"]:
            lineas.append((f"Prima de servicios ({pr['desde']:%d/%m/%Y} a {retiro:%d/%m/%Y})", pr["dias"], pr["valor"]))
        if ce["valor"]:
            lineas.append((f"Cesantías ({ce['desde']:%d/%m/%Y} a {retiro:%d/%m/%Y})", ce["dias"], ce["valor"]))
            lineas.append(("Intereses sobre cesantías (12 % anual)", ce["dias"], ce["intereses"]))
        va = vacaciones(e, retiro)
        if vacaciones_compensar and va["valor_pendiente"]:
            lineas.append((f"Vacaciones compensadas ({va['pendientes']} días pendientes)", va["pendientes"], va["valor_pendiente"]))
        ind, nota = indemnizacion(e, retiro, motivo)
        if ind:
            lineas.append(("Indemnización por despido sin justa causa", None, ind))
        deducciones = []
        if dias_salario:
            salario_pend = _peso(Decimal(e.salario) / 30 * int(dias_salario))
            deducciones.append(("Salud (4 %) sobre salario pendiente", _peso(salario_pend * Decimal("0.04"))))
            if not e.pensionado:
                deducciones.append(("Pensión (4 %) sobre salario pendiente", _peso(salario_pend * Decimal("0.04"))))
        total = sum((x[2] for x in lineas), CERO)
        total_ded = sum((x[1] for x in deducciones), CERO)
        avisos = []
        if pr.get("detalle", {}).get("promedio_variable"):
            avisos.append("La base de prima y cesantías incluye el promedio de horas extras y bonificaciones salariales del periodo.")
        if ce["valor"] and retiro.month > 1:
            avisos.append("Si ya consignó las cesantías del año anterior, esta liquidación solo incluye las del año en curso.")
        if nota:
            avisos.append(nota)
        avisos.append("La indemnización por vacaciones, la prima y las cesantías no llevan aportes a seguridad social.")
        return {"empleado": e.nombre, "documento": e.documento, "cargo": e.cargo, "contrato": e.get_contrato_display(),
                "ingreso": e.fecha_ingreso, "retiro": retiro, "motivo": MOTIVOS[motivo], "salario": e.salario,
                "base_prestaciones": pr.get("base") or ce.get("base") or CERO, "dias_totales": dias_entre(e.fecha_ingreso, retiro),
                "lineas": [{"concepto": c, "dias": d, "valor": v} for c, d, v in lineas],
                "deducciones": [{"concepto": c, "valor": v} for c, v in deducciones],
                "total": total, "total_deducciones": total_ded, "neto": total - total_ded, "avisos": avisos,
                "vacaciones": va}
    finally:
        e.fecha_retiro = original


def prestaciones_empresa(empresa, tipo, corte):
    """Prima (semestre del corte) o cesantías e intereses (año del corte) de todos los empleados activos en el periodo."""
    filas = []
    inicio = date(corte.year, 1 if (tipo == "cesantias" or corte.month <= 6) else 7, 1)
    for e in Empleado.objects.filter(empresa=empresa, fecha_ingreso__lte=corte).exclude(fecha_retiro__lt=inicio):
        if tipo == "prima":
            r = prima(e, corte)
            filas.append({"empleado": e.nombre, "documento": e.documento, "dias": r["dias"], "base": r["base"], "valor": r["valor"]})
        else:
            r = cesantias(e, corte)
            filas.append({"empleado": e.nombre, "documento": e.documento, "fondo": e.fondo_cesantias, "dias": r["dias"],
                          "base": r["base"], "valor": r["valor"], "intereses": r["intereses"]})
    totales = {k: sum((f.get(k) or CERO for f in filas), CERO) for k in ("valor", "intereses")}
    return {"tipo": tipo, "desde": inicio, "corte": corte, "filas": filas, "totales": totales}


def libro_vacaciones(empresa, corte):
    filas = []
    for e in Empleado.objects.filter(empresa=empresa, activo=True, fecha_ingreso__lte=corte):
        v = vacaciones(e, corte)
        filas.append({"empleado": e.nombre, "documento": e.documento, "ingreso": e.fecha_ingreso, **v})
    return {"corte": corte, "filas": filas, "total_pendiente": sum((f["valor_pendiente"] for f in filas), CERO)}


def contratos(empresa, hoy=None):
    """Estado de los contratos: término fijo por vencer (preaviso de 30 días, art. 46 CST) y periodos de prueba."""
    hoy = hoy or date.today()
    filas = []
    for e in Empleado.objects.filter(empresa=empresa, activo=True):
        alerta = ""
        if e.contrato == "FIJ" and e.fecha_fin_contrato:
            faltan = (e.fecha_fin_contrato - hoy).days
            if faltan < 0:
                alerta = "Plazo vencido: si sigue trabajando, el contrato se prorrogó por un periodo igual."
            elif faltan <= 45:
                alerta = f"Vence en {faltan} días: el preaviso de no prórroga es de 30 días antes."
        elif (hoy - e.fecha_ingreso).days <= 60:
            alerta = "En periodo de prueba."
        filas.append({"id": e.id, "empleado": e.nombre, "documento": e.documento, "cargo": e.cargo, "contrato": e.get_contrato_display(),
                      "tipo": e.contrato, "ingreso": e.fecha_ingreso, "fin": e.fecha_fin_contrato, "salario": e.salario, "alerta": alerta})
    return sorted(filas, key=lambda f: (not f["alerta"], f["empleado"]))
