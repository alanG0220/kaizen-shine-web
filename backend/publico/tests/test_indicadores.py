from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from publico.indicadores import sancion_minima


class IndicadoresTest(TestCase):
    def setUp(self):
        cache.clear()

    def test_sancion_minima_redondeada_a_mil(self):
        # 10 UVT aproximadas al múltiplo de mil (arts. 639 y 868 E.T.)
        self.assertEqual([sancion_minima(u) for u in (52374, 49799, 47065, 35607)], [524000, 498000, 471000, 356000])

    def test_endpoint_publico_con_trm(self):
        class R:
            def json(self):
                return [{"valor": "3486.37", "vigenciadesde": "2026-12-10T00:00:00.000", "vigenciahasta": "2026-12-10T00:00:00.000"}]

        with mock.patch("publico.indicadores.requests.get", return_value=R()):
            r = APIClient().get("/api/publico/indicadores/")
        self.assertEqual(r.status_code, 200)
        v = r.data["vigente"]
        self.assertEqual((v["anio"], v["uvt"], v["sancion_minima"], v["salario_integral"], v["minimo_mas_auxilio"]),
                         (2026, 52374, 524000, 22761765, 2000000))
        self.assertEqual(v["aumento_salario"], 23.0)
        self.assertEqual(r.data["trm"]["valor"], 3486.37)
        self.assertEqual(len(r.data["historico"]), 9)

    def test_sin_trm_igual_responde(self):
        with mock.patch("publico.indicadores.requests.get", side_effect=OSError("sin red")):
            r = APIClient().get("/api/publico/indicadores/")
        self.assertEqual((r.status_code, r.data["trm"]), (200, None))
