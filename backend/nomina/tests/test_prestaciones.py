"""Prima, cesantías, libro de vacaciones y liquidación del contrato. Datos ficticios."""
from datetime import date
from decimal import Decimal as D

from django.test import TestCase

from config import pruebas as P
from nomina import prestaciones as PR
from nomina.models import Novedad, Periodo
from nomina.tests.test_nomina import empleado


class PrestacionesTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222")
        # 2.000.000 ≤ 2 SMMLV: el auxilio de transporte (249.095) entra a la base
        self.x = empleado(self.e, fecha_ingreso=date(2026, 1, 1))

    def test_prima_cesantias_e_intereses(self):
        corte = date(2026, 12, 31)
        p = PR.prima(self.x, corte)
        self.assertEqual((p["dias"], p["base"], p["valor"]), (180, D(2249095), D(1124548)))
        c = PR.cesantias(self.x, corte)
        self.assertEqual((c["dias"], c["valor"], c["intereses"]), (360, D(2249095), D(269891)))

    def test_licencia_no_remunerada_y_vacaciones(self):
        per = Periodo.objects.create(empresa=self.e, desde=date(2026, 3, 1), hasta=date(2026, 3, 31))
        Novedad.objects.create(periodo=per, empleado=self.x, tipo="LNR", cantidad=10)
        Novedad.objects.create(periodo=per, empleado=self.x, tipo="VAC", cantidad=5)
        self.assertEqual(PR.dias_laborados(self.x, date(2026, 1, 1), date(2026, 6, 30)), 170)
        v = PR.vacaciones(self.x, date(2026, 12, 31))
        self.assertEqual((v["causados"], v["disfrutados"], v["pendientes"]), (D("14.58"), D(5), D("9.58")))

    def test_liquidacion_sin_justa_causa(self):
        self.x.fecha_ingreso = date(2025, 7, 1)
        self.x.save()
        r = PR.liquidar_contrato(self.x, date(2026, 12, 30), "SJC", dias_salario=10)
        conceptos = {l["concepto"].split(" (")[0]: l["valor"] for l in r["lineas"]}
        # 1,5 años, menos de 10 SMMLV: 30 días + 20 × 0,5 = 40 días de salario
        self.assertEqual(conceptos["Indemnización por despido sin justa causa"], D(2666667))
        self.assertIn("Prima de servicios", conceptos)
        self.assertEqual(r["neto"], r["total"] - r["total_deducciones"])
        self.assertIsNone(self.x.fecha_retiro)  # calcular no cambia la ficha

    def test_api(self):
        from nomina.models import ParametroAnual

        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        c = P.cliente("conta", self.e)
        self.assertEqual(c.get("/api/nomina/prestaciones/", {"tipo": "prima", "corte": "2026-12-31"}).data["filas"][0]["valor"], D(1124548))
        r = c.get("/api/nomina/prestaciones/", {"tipo": "vacaciones", "corte": "2026-12-31", "formato": "xlsx"})
        self.assertTrue(r.content.startswith(b"PK"))
        r = c.post(f"/api/nomina/empleados/{self.x.id}/liquidacion-contrato/", {"retiro": "2026-12-31", "motivo": "REN", "formato": "pdf"},
                   format="json")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertEqual(c.get("/api/nomina/contratos/").data["contratos"][0]["empleado"], "Laura Prueba")
        if not ParametroAnual.objects.filter(anio=2030).exists():
            r = c.get("/api/nomina/prestaciones/", {"tipo": "prima", "corte": "2030-06-30"})
            self.assertEqual(r.status_code, 400)
