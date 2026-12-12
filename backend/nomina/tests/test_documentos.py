"""Desprendibles en PDF y por correo, impresión de la nómina y archivo de pago del banco. Datos ficticios."""
from unittest import mock

from django.test import TestCase

from config import pruebas as P
from contabilidad.models import Movimiento
from empresas import puc


class DocumentosNominaTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222")
        puc.aplicar(self.e)
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        self.c = P.cliente("conta", self.e)
        self.c.put("/api/nomina/configuracion/", {"arl": "ARL Sura", "caja": "Comfenalco Cartagena"}, format="json")
        r = self.c.post("/api/nomina/empleados/", {
            "nombres": "Pedro", "apellidos": "Ficticio", "documento": "1000000009", "fecha_ingreso": "2026-01-01",
            "salario": "2000000", "correo": "pedro@ejemplo.com", "eps": "Sanitas", "fondo_pension": "Porvenir",
            "fondo_cesantias": "Porvenir", "banco": "BANCOLOMBIA", "tipo_cuenta": "AHO", "numero_cuenta": "123-456-789"},
            format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["cuenta_bancaria"], {"banco": "BANCOLOMBIA", "tipo": "AHO", "numero": "123456789"})
        self.p = self.c.post("/api/nomina/periodos/", {"tipo": "MEN", "anio": 2026, "mes": 12}, format="json").data
        self.liq = self.c.post(f"/api/nomina/periodos/{self.p['id']}/liquidar/").data

    def test_pdfs_y_correo(self):
        r = self.c.get(f"/api/nomina/liquidaciones/{self.liq['liquidaciones'][0]['id']}/pdf/")
        self.assertTrue(r.content.startswith(b"%PDF"))
        r = self.c.get(f"/api/nomina/periodos/{self.p['id']}/pdf/")
        self.assertTrue(r.content.startswith(b"%PDF"))
        with mock.patch("config.correo.enviar_correo", return_value=True) as enviar:
            r = self.c.post(f"/api/nomina/periodos/{self.p['id']}/enviar-desprendibles/")
        self.assertEqual(r.data["enviados"], ["Pedro Ficticio"])
        self.assertEqual(enviar.call_args.kwargs["adjuntos"][0]["filename"], "desprendible-20261231-1000000009.pdf")

    def test_archivo_de_pago_y_tercero_en_el_asiento(self):
        self.assertEqual(self.c.post(f"/api/nomina/periodos/{self.p['id']}/archivo-pago/", {}, format="json").status_code, 400)
        self.e.programa_contable = "KAI"
        self.e.save(update_fields=["programa_contable"])
        with self.captureOnCommitCallbacks(execute=True):
            r = self.c.post(f"/api/nomina/periodos/{self.p['id']}/aprobar/")
        self.assertEqual(r.data["estado"], "APR")
        # el salario por pagar queda a nombre del empleado
        self.assertTrue(Movimiento.objects.filter(comprobante__empresa=self.e, cuenta__codigo__startswith="2505",
                                                  tercero__nit="1000000009").exists())
        f = self.c.post("/api/contabilidad/formatos-pago/", {"plantilla": "generico_csv", "cuenta_origen": "111"}, format="json").data
        r = self.c.post(f"/api/nomina/periodos/{self.p['id']}/archivo-pago/", {"formato": f["id"], "fecha_pago": "2026-12-30"},
                        format="json")
        self.assertEqual(r.status_code, 200, getattr(r, "data", r.content[:200]))
        texto = r.content.decode("latin-1")
        self.assertIn("1000000009", texto)
        self.assertIn("123456789", texto)
