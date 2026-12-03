"""
Reglas laborales de Colombia que cambian por fecha. Fuentes:
- Ley 2101 de 2021: jornada de 44 h desde el 15/07/2025 y de 42 h desde el 15/07/2026.
- Ley 2466 de 2025: nocturno desde las 7 p. m. (25/12/2025); recargo dominical y festivo
  80 % desde el 01/07/2025, 90 % desde el 01/07/2026 y 100 % desde el 01/07/2027.
- Ley 797 de 2003: Fondo de Solidaridad Pensional. La Ley 2381 de 2024 cambia esta tabla desde
  el 01/04/2027 (fecha fijada por la Corte Constitucional); se actualiza cuando se reglamente.
- Decreto 1072 de 2015: tarifas ARL por clase de riesgo.
- Art. 383 E.T.: tabla de retención en la fuente para rentas de trabajo (en UVT).
"""
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError

UNO = Decimal("1")
CIEN = Decimal("100")


def pesos(v):
    return Decimal(v).quantize(UNO, rounding=ROUND_HALF_UP)


def parametros(anio, falla=True):
    from .models import ParametroAnual

    p = ParametroAnual.objects.filter(anio=anio).first()
    if p is None and falla:
        raise ValidationError(f"Faltan los parámetros de nómina de {anio} (salario mínimo, auxilio de transporte y UVT).")
    return p


def horas_semana(fecha):
    if fecha >= date(2026, 7, 15):
        return 42
    if fecha >= date(2025, 7, 15):
        return 44
    if fecha >= date(2024, 7, 15):
        return 46
    return 47


def horas_mes(fecha):
    """Divisor de la hora ordinaria: horas semanales × 30 / 6 (44 h → 220; 42 h → 210)."""
    return Decimal(horas_semana(fecha) * 5)


def recargo_dominical(fecha):
    if fecha >= date(2027, 7, 1):
        return Decimal("1.00")
    if fecha >= date(2026, 7, 1):
        return Decimal("0.90")
    if fecha >= date(2025, 7, 1):
        return Decimal("0.80")
    return Decimal("0.75")


NOCTURNO = Decimal("0.35")
EXTRA_DIURNA = Decimal("0.25")
EXTRA_NOCTURNA = Decimal("0.75")


def factor_hora(tipo, fecha):
    """Cuánto de la hora ordinaria se paga por cada hora de la novedad."""
    d = recargo_dominical(fecha)
    return {
        "HED": UNO + EXTRA_DIURNA,
        "HEN": UNO + EXTRA_NOCTURNA,
        "RN": NOCTURNO,
        "RDD": d,
        "RDN": d + NOCTURNO,
        "HEDD": UNO + d + EXTRA_DIURNA,
        "HEND": UNO + d + EXTRA_NOCTURNA,
    }[tipo]


ARL = {"1": Decimal("0.00522"), "2": Decimal("0.01044"), "3": Decimal("0.02436"), "4": Decimal("0.04350"),
       "5": Decimal("0.06960")}


def fondo_solidaridad(ibc, smmlv):
    """Porcentaje adicional a cargo del trabajador desde 4 salarios mínimos (Ley 797 de 2003)."""
    veces = ibc / smmlv
    if veces < 4:
        return Decimal("0")
    if veces < 16:
        return Decimal("0.01")
    if veces >= 20:
        return Decimal("0.02")
    return Decimal("0.01") + Decimal("0.002") * (int(veces) - 15)


# Art. 383 E.T. (rangos mensuales en UVT): desde, tarifa, UVT que se suman
TABLA_383 = [
    (Decimal(2300), Decimal("0.39"), Decimal(770)),
    (Decimal(945), Decimal("0.37"), Decimal(268)),
    (Decimal(640), Decimal("0.35"), Decimal(162)),
    (Decimal(360), Decimal("0.33"), Decimal(69)),
    (Decimal(150), Decimal("0.28"), Decimal(10)),
    (Decimal(95), Decimal("0.19"), Decimal(0)),
]


def retencion_383(base_pesos, uvt):
    """Retención mensual por la tabla del art. 383, redondeada al múltiplo de mil más cercano."""
    base = base_pesos / uvt
    for desde, tarifa, suma in TABLA_383:
        if base > desde:
            uvts = (base - desde) * tarifa + suma
            return (uvts * uvt / 1000).quantize(UNO, rounding=ROUND_HALF_UP) * 1000
    return Decimal(0)
