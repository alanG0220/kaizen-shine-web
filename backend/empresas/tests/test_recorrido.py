"""
Recorrido de humo: todas las rutas GET de la API, con cada rol (plataforma, administrador de la firma, contador,
auxiliar y usuario cliente), no pueden fallar con error 500 ni excepción. Datos ficticios.
"""
import re

from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver

from config import pruebas as P
from empresas import puc

NO_GET = ("auth/", "dian/sincronizar/", "respaldo", "webhook", "salud")


def _rutas(patrones=None, prefijo=""):
    for p in patrones if patrones is not None else get_resolver().url_patterns:
        if isinstance(p, URLResolver):
            yield from _rutas(p.url_patterns, prefijo + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield prefijo + str(p.pattern)


def _concreta(ruta, ids):
    ruta = ruta.lstrip("^").rstrip("$")
    ruta = re.sub(r"<int:[a-z_]*empresa[a-z_]*>", str(ids["empresa"]), ruta)
    ruta = re.sub(r"<int:[a-z_]+>", str(ids["pk"]), ruta)
    ruta = re.sub(r"<str:periodo>", "2026-11", ruta)
    ruta = re.sub(r"<[a-z]+:[a-z_]+>", "x", ruta)
    return "/" + ruta


class RecorridoTest(TestCase):
    def test_ninguna_ruta_get_falla(self):
        org = P.org("Firma Recorrido")
        e = P.empresa(org, "900565656", "Recorrido Ficticio SAS", programa="KAI")
        puc.aplicar(e)
        P.usuario("plat-rec", plataforma=True)
        P.usuario("adm-rec", org, admin_org=True)
        P.usuario("con-rec", org, accesos=[(e, "CON")])
        P.usuario("aux-rec", org, accesos=[(e, "AUX")])
        P.usuario("cli-rec", cliente_de=e)
        rutas = sorted({r for r in _rutas() if r.startswith("api/") and not any(x in r for x in NO_GET)})
        self.assertGreater(len(rutas), 100)
        fallas = []
        for usuario in ("plat-rec", "adm-rec", "con-rec", "aux-rec", "cli-rec"):
            c = P.cliente(usuario, e)
            c.raise_request_exception = False
            for r in rutas:
                url = _concreta(r, {"empresa": e.id, "pk": e.id})
                try:
                    status = c.get(url).status_code
                except Exception as ex:  # noqa: BLE001
                    fallas.append(f"{usuario} GET {url}: {type(ex).__name__}: {ex}"[:300])
                    continue
                if status >= 500:
                    fallas.append(f"{usuario} GET {url}: {status}")
        self.assertEqual(fallas, [], "\n".join(fallas))
