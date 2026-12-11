"""
Indicadores para la página pública (kaizengbsas.com): UVT, salario mínimo, auxilio de transporte, sanción mínima y TRM.

Los del año salen de nomina.ParametroAnual (los mismos que usa la nómina); los años anteriores que no estén en la base,
de HISTORICO. La TRM es la oficial de la Superintendencia Financiera publicada en datos.gov.co (conjunto 32sa-8pi3),
guardada en caché unas horas para no consultar en cada visita.
"""
import logging
from decimal import ROUND_HALF_UP, Decimal

import requests
from django.core.cache import cache

log = logging.getLogger(__name__)

# año: (salario mínimo, auxilio de transporte, UVT) — decretos del salario mínimo y resoluciones DIAN de la UVT
HISTORICO = {
    2018: (781242, 88211, 33156), 2019: (828116, 97032, 34270), 2020: (877803, 102854, 35607),
    2021: (908526, 106454, 36308), 2022: (1000000, 117172, 38004), 2023: (1160000, 140606, 42412),
    2024: (1300000, 162000, 47065), 2025: (1423500, 200000, 49799), 2026: (1750905, 249095, 52374),
}
URL_TRM = "https://www.datos.gov.co/resource/32sa-8pi3.json?$order=vigenciadesde%20DESC&$limit=1"
CACHE_TRM = "publico:trm"


def sancion_minima(uvt):
    """10 UVT (art. 639 E.T.), aproximado al múltiplo de mil más cercano (art. 868 E.T.)."""
    return int((Decimal(uvt) * 10 / 1000).quantize(Decimal("1"), ROUND_HALF_UP) * 1000)


def _pct(actual, anterior):
    return float(((Decimal(actual) / Decimal(anterior) - 1) * 100).quantize(Decimal("0.01"))) if anterior else None


def trm():
    dato = cache.get(CACHE_TRM)
    if dato is not None:
        return dato or None
    try:
        r = requests.get(URL_TRM, timeout=6)
        fila = r.json()[0]
        dato = {"valor": float(fila["valor"]), "fecha": fila["vigenciadesde"][:10], "hasta": fila["vigenciahasta"][:10],
                "fuente": "Superintendencia Financiera (datos.gov.co)"}
        cache.set(CACHE_TRM, dato, 3 * 3600)
    except Exception:  # noqa: BLE001 - la página se muestra sin TRM si la fuente no responde
        log.warning("No se pudo consultar la TRM", exc_info=True)
        cache.set(CACHE_TRM, {}, 15 * 60)
        return None
    return dato


def indicadores():
    from nomina.models import ParametroAnual

    anios = dict(HISTORICO)
    for p in ParametroAnual.objects.all():
        anios[p.anio] = (int(p.salario_minimo), int(p.auxilio_transporte), int(p.uvt))
    filas = []
    for anio in sorted(anios, reverse=True)[:9]:
        smmlv, aux, uvt = anios[anio]
        ant = anios.get(anio - 1)
        filas.append({"anio": anio, "salario_minimo": smmlv, "auxilio_transporte": aux, "uvt": uvt,
                      "sancion_minima": sancion_minima(uvt), "minimo_mas_auxilio": smmlv + aux,
                      "salario_integral": smmlv * 13,  # 10 SMMLV + 30 % de factor prestacional (art. 132 CST)
                      "aumento_salario": _pct(smmlv, ant[0]) if ant else None,
                      "aumento_auxilio": _pct(aux, ant[1]) if ant else None,
                      "aumento_uvt": _pct(uvt, ant[2]) if ant else None})
    return {"vigente": filas[0], "historico": filas, "trm": trm()}
