"""
Calendario de vencimientos calculado por reglas, para no depender de digitar fechas cada año.

- Festivos de Colombia (Ley 51 de 1983, «Ley Emiliani», y los que dependen de la Pascua).
- DIAN (Decreto 2229 de 2023, plazos en días hábiles «para 2024 y siguientes»): retención en la fuente,
  IVA e INC bimestral y cuatrimestral y anticipos del Régimen SIMPLE vencen entre el día hábil 7 y el 16
  del mes siguiente al periodo, según el último dígito del NIT (1 → 7.º … 9 → 15.º, 0 → 16.º).
  La regla reproduce las 99 fechas DIAN del control 2026 de Kaizen.
- PILA (Decreto 1990 de 2016): día hábil del mes según los dos últimos dígitos.
- Nómina electrónica (Resolución DIAN 000013 de 2021): 10.º día hábil del mes siguiente.
- MinTIC: último día hábil del mes siguiente al trimestre.
- Fechas internas de Kaizen (contabilidad mensual), ajustables.

No incluye lo que se fija cada año por resolución (Bogotá: ICA y ReteICA; renta, exógena, RST anual,
Supersalud): esas fechas se cargan cuando se publiquen. Nunca sobrescribe una fecha ya cargada.
"""
from datetime import date, timedelta

from django.db import transaction

from .models import Festivo, Obligacion, Vencimiento
from .servicios import PILA

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
         "Noviembre", "Diciembre"]
ABREV = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
FUENTE_DIAN = "Decreto 2229 de 2023: día hábil 7 a 16 del mes siguiente según el último dígito (calculado)"


# --------------------------------------------------------------------------- festivos
def _pascua(anio):
    """Domingo de Pascua (algoritmo de Butcher)."""
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(anio, mes, dia)


def _lunes(d):
    """Ley Emiliani: el festivo se corre al lunes siguiente si no cae en lunes."""
    return d + timedelta(days=(7 - d.weekday()) % 7)


def festivos_colombia(anio):
    p = _pascua(anio)
    lista = [
        (date(anio, 1, 1), "Año Nuevo"), (_lunes(date(anio, 1, 6)), "Reyes Magos"),
        (_lunes(date(anio, 3, 19)), "San José"), (p - timedelta(days=3), "Jueves Santo"),
        (p - timedelta(days=2), "Viernes Santo"), (date(anio, 5, 1), "Día del Trabajo"),
        (p + timedelta(days=43), "Ascensión del Señor"), (p + timedelta(days=64), "Corpus Christi"),
        (p + timedelta(days=71), "Sagrado Corazón"), (_lunes(date(anio, 6, 29)), "San Pedro y San Pablo"),
        (date(anio, 7, 20), "Independencia"), (date(anio, 8, 7), "Batalla de Boyacá"),
        (_lunes(date(anio, 8, 15)), "Asunción de la Virgen"), (_lunes(date(anio, 10, 12)), "Día de la Raza"),
        (_lunes(date(anio, 11, 1)), "Todos los Santos"), (_lunes(date(anio, 11, 11)), "Independencia de Cartagena"),
        (date(anio, 12, 8), "Inmaculada Concepción"), (date(anio, 12, 25), "Navidad"),
    ]
    return sorted(lista)


# --------------------------------------------------------------------------- días hábiles
class Habiles:
    def __init__(self, feriados):
        self.feriados = set(feriados)

    def es(self, d):
        return d.weekday() < 5 and d not in self.feriados

    def n(self, anio, mes, n):
        d, c = date(anio, mes, 1), 0
        while True:
            if self.es(d):
                c += 1
                if c == n:
                    return d
            d += timedelta(days=1)

    def ultimo(self, anio, mes):
        d = (date(anio + (mes == 12), mes % 12 + 1, 1)) - timedelta(days=1)
        while not self.es(d):
            d -= timedelta(days=1)
        return d


def _siguiente(anio, mes):
    return (anio + 1, 1) if mes == 12 else (anio, mes + 1)


# --------------------------------------------------------------------------- reglas
def _por_digito(h, anio, mes):
    """{dígito: fecha} del día hábil 7 al 16 del mes indicado."""
    return {str(k % 10): h.n(anio, mes, 6 + k) for k in range(1, 11)}


def reglas(anio, h):
    """Lista de (obligación, periodo, clave, fecha, fuente) de los periodos del año."""
    filas = []
    for m in range(1, 13):  # mensuales
        sa, sm = _siguiente(anio, m)
        periodo = f"{MESES[m - 1]} {anio}"
        for dig, f in _por_digito(h, sa, sm).items():
            filas.append(("Retención en la fuente", periodo, dig, f, FUENTE_DIAN))
        filas.append(("Nómina electrónica", f"Nómina {MESES[m - 1].lower()} {anio}", "Todos", h.n(sa, sm, 10),
                      "Res. DIAN 000013 de 2021, art. 8 (10 días hábiles)"))
        for obl, n, texto in [("Facturación y ventas", 3, "día hábil 3"), ("Causación de compras", 5, "día hábil 5"),
                              ("Egresos (pagos)", 5, "día hábil 5"), ("Conciliaciones bancarias", 8, "día hábil 8")]:
            filas.append((obl, periodo, "Todos", h.n(sa, sm, n), f"Fecha interna Kaizen: {texto} del mes siguiente (ajustable)"))
        filas.append(("Liquidación de nómina", periodo, "Todos", h.ultimo(anio, m),
                      "Fecha interna Kaizen: último día hábil del mes (ajustable)"))
        for _, _, dia in PILA:
            filas.append(("PILA (seguridad social)", f"Pago {MESES[m - 1].lower()} {anio}", str(dia), h.n(anio, m, dia),
                          "Decreto 1990 de 2016"))
    for b in range(6):  # bimestrales
        fin = 2 * b + 2
        sa, sm = _siguiente(anio, fin)
        periodo = f"Bimestre {b + 1} {anio} ({ABREV[fin - 2]}-{ABREV[fin - 1]})"
        for obl in ("IVA bimestral", "INC bimestral", "Anticipo SIMPLE"):
            for dig, f in _por_digito(h, sa, sm).items():
                filas.append((obl, periodo, dig, f, FUENTE_DIAN))
    for c in range(3):  # cuatrimestrales
        fin = 4 * c + 4
        sa, sm = _siguiente(anio, fin)
        periodo = f"Cuatrimestre {c + 1} {anio} ({ABREV[fin - 4]}-{ABREV[fin - 1]})"
        for dig, f in _por_digito(h, sa, sm).items():
            filas.append(("IVA cuatrimestral", periodo, dig, f, FUENTE_DIAN))
    for t in range(4):  # trimestrales
        fin = 3 * t + 3
        sa, sm = _siguiente(anio, fin)
        filas.append(("Contraprestación MinTIC", f"Trimestre {t + 1} {anio} ({ABREV[fin - 3]}-{ABREV[fin - 1]})", "Todos",
                      h.ultimo(sa, sm), "MinTIC: dentro del mes siguiente al trimestre (último día hábil)"))
    return filas


PENDIENTES = ["ReteICA Bogotá", "ICA Bogotá bimestral", "ICA Bogotá anual", "Renta persona jurídica",
              "Renta persona natural", "Exógena nacional", "Exógena distrital", "Declaración anual SIMPLE (RST)",
              "IVA anual SIMPLE", "Supersalud", "Contribución CRC", "Renovación matrícula mercantil"]


@transaction.atomic
def cargar(organizacion, anio):
    """
    Carga los festivos (del año y el siguiente) y los vencimientos calculados de los periodos del año.
    No sobrescribe fechas existentes: si una ya cargada es distinta, la reporta.
    """
    r = {"festivos": 0, "vencimientos": 0, "ya_estaban": 0, "diferentes": [], "sin_obligacion": set(),
         "pendientes_por_resolucion": PENDIENTES}
    for a in (anio, anio + 1):
        for f, nombre in festivos_colombia(a):
            r["festivos"] += Festivo.objects.get_or_create(fecha=f, defaults={"nombre": nombre})[1]
    h = Habiles(Festivo.objects.values_list("fecha", flat=True))
    obligaciones = {o.nombre: o for o in Obligacion.objects.filter(responsabilidad__organizacion=organizacion)}
    for nombre, periodo, clave, fecha, fuente in reglas(anio, h):
        o = obligaciones.get(nombre)
        if o is None:
            r["sin_obligacion"].add(nombre)
            continue
        v, nuevo = Vencimiento.objects.get_or_create(obligacion=o, periodo=periodo, clave=clave,
                                                     defaults={"fecha": fecha, "fuente": fuente[:200]})
        if nuevo:
            r["vencimientos"] += 1
        else:
            r["ya_estaban"] += 1
            if v.fecha != fecha:
                r["diferentes"].append(f"{nombre} · {periodo} · {clave}: cargada {v.fecha:%d/%m/%Y}, regla {fecha:%d/%m/%Y}")
    r["sin_obligacion"] = sorted(r["sin_obligacion"])
    r["diferentes"] = r["diferentes"][:50]
    return r
