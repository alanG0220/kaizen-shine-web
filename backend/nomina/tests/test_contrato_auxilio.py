"""Auxilio extralegal en la liquidación y contrato de trabajo en Word. Datos ficticios."""
import io
from datetime import date

from django.test import TestCase

from config import pruebas as P
from nomina import liquidar as L
from nomina.contrato import ContratoNoDisponible, generar, periodo_prueba
from nomina.models import Liquidacion, Periodo
from nomina.tests.test_nomina import empleado, lineas


class AuxilioExtralegalTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222")
        self.dic = Periodo.objects.create(empresa=self.e, desde=date(2026, 12, 1), hasta=date(2026, 12, 31))

    def test_no_salarial_no_cotiza_ni_entra_a_prestaciones(self):
        base = empleado(self.e, "1000000001")
        con = empleado(self.e, "1000000002", auxilio_extralegal=300000, auxilio_extralegal_concepto="Auxilio de alimentación")
        L.liquidar(self.dic)
        a, b = Liquidacion.objects.get(empleado=base), Liquidacion.objects.get(empleado=con)
        v = lineas(b)
        self.assertEqual(v["Auxilio de alimentación (no salarial)"], 300000)
        self.assertEqual(a.ibc, b.ibc)  # 300.000 no supera el 40 %: no cotiza
        self.assertEqual(lineas(a)["Cesantías (8,33 %)"], v["Cesantías (8,33 %)"])
        self.assertEqual(b.devengado - a.devengado, 300000)

    def test_salarial_cotiza_y_entra_a_prestaciones(self):
        base = empleado(self.e, "1000000001")
        con = empleado(self.e, "1000000002", auxilio_extralegal=300000, auxilio_extralegal_salarial=True)
        L.liquidar(self.dic)
        a, b = Liquidacion.objects.get(empleado=base), Liquidacion.objects.get(empleado=con)
        self.assertEqual(b.ibc - a.ibc, 300000)
        self.assertGreater(lineas(b)["Cesantías (8,33 %)"], lineas(a)["Cesantías (8,33 %)"])


class ContratoTest(TestCase):
    def setUp(self):
        self.e = P.empresa(P.org(), "900111222")

    def test_indefinido_con_auxilio_no_salarial(self):
        from docx import Document

        x = empleado(self.e, cargo="Mesero ficticio", direccion="Calle 1 # 2-3", telefono="3000000000", ciudad="Bogotá",
                     auxilio_extralegal=200000, auxilio_extralegal_concepto="Auxilio de alimentación")
        texto = "\n".join(p.text for p in Document(io.BytesIO(generar(x))).paragraphs)
        self.assertIn("CONTRATO INDIVIDUAL DE TRABAJO A TÉRMINO INDEFINIDO", texto)
        self.assertIn("artículo 128", texto)
        self.assertIn("dos (2) meses", texto)

    def test_fijo_y_aprendizaje(self):
        x = empleado(self.e, contrato="FIJ", fecha_ingreso=date(2026, 12, 1))
        with self.assertRaisesMessage(ContratoNoDisponible, "fecha de terminación"):
            generar(x)
        x.fecha_fin_contrato = date(2027, 5, 31)  # 182 días: prueba de 36 días (la quinta parte)
        self.assertEqual(periodo_prueba(x), "36 días")
        self.assertTrue(generar(x).startswith(b"PK"))
        x.contrato = "APR"
        with self.assertRaisesMessage(ContratoNoDisponible, "SENA"):
            generar(x)

    def test_api(self):
        P.usuario("conta", self.e.organizacion, accesos=[(self.e, "CON")])
        x = empleado(self.e)
        r = P.cliente("conta", self.e).get(f"/api/nomina/empleados/{x.id}/contrato/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"PK"))
