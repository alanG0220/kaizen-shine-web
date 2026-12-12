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


class ComprobanteLiquidacionTest(TestCase):
    """Al registrar el retiro se contabiliza el comprobante de liquidación contra lo provisionado por la nómina."""

    def test_contabiliza_contra_las_provisiones(self):
        from contabilidad.models import Comprobante
        from empresas import puc

        org = P.org()
        e = P.empresa(org, "900111222", programa="KAI")
        puc.aplicar(e)
        P.usuario("conta", org, accesos=[(e, "CON")])
        c = P.cliente("conta", e)
        c.put("/api/nomina/configuracion/", {"arl": "ARL Sura", "caja": "Comfenalco Cartagena"}, format="json")
        x = c.post("/api/nomina/empleados/", {"nombres": "Pedro", "apellidos": "Ficticio", "documento": "1000000009",
                                              "fecha_ingreso": "2026-12-01", "salario": "2000000", "eps": "Sanitas",
                                              "fondo_pension": "Porvenir", "fondo_cesantias": "Porvenir"}, format="json").data
        p = c.post("/api/nomina/periodos/", {"tipo": "MEN", "anio": 2026, "mes": 12}, format="json").data
        c.post(f"/api/nomina/periodos/{p['id']}/liquidar/")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(c.post(f"/api/nomina/periodos/{p['id']}/aprobar/").data["estado"], "APR")
        r = c.post(f"/api/nomina/empleados/{x['id']}/liquidacion-contrato/",
                   {"retiro": "2026-12-31", "motivo": "SJC", "dias_salario": 0, "registrar_retiro": True}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        comp = Comprobante.objects.get(clase="LIQ")
        self.assertEqual(r.data["comprobante"], f"LIQ-{comp.numero}")
        movs = list(comp.movimientos.select_related("cuenta"))
        self.assertEqual(sum(m.debito for m in movs), sum(m.credito for m in movs))
        # la prima de diciembre ya estaba provisionada en la 252005: se carga allí, no otra vez al gasto
        self.assertTrue(any(m.cuenta.codigo.startswith("252005") and m.debito for m in movs))
        self.assertTrue(any(m.cuenta.codigo.startswith("510560") for m in movs))  # indemnización
        self.assertTrue(any(m.cuenta.codigo.startswith("250505") and m.credito == D(r.data["neto"]) for m in movs))
        from nomina.models import Empleado

        self.assertFalse(Empleado.objects.get(pk=x["id"]).activo)
