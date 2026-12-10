"""Ventas con tarjeta y plataformas por cobrar en auxiliares de la 1305 y su abono al banco (datos ficticios)."""
from datetime import date
from decimal import Decimal as D

from django.test import TestCase

from config import pruebas as P
from contabilidad import servicios as S
from contabilidad.models import Clase
from empresas import puc
from empresas.models import CuentaPUC, FormaPago


class RecaudosTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900444555", programa="KAI")
        puc.aplicar(self.e)
        P.usuario("con", self.org, accesos=[(self.e, "CON")])
        self.c = P.cliente("con", self.e)
        self.banco = CuentaPUC.objects.get(empresa=self.e, codigo="111005")

    def test_preparar_vender_y_abonar(self):
        r = self.c.post("/api/contabilidad/recaudos/preparar/", {}, format="json").data
        self.assertEqual((len(r["creadas"]), r["errores"]), (4, []))
        tarjeta = FormaPago.objects.get(empresa=self.e, nombre="Tarjetas (datáfono)")
        self.assertEqual((tarjeta.cuenta.codigo, tarjeta.cuenta.nombre), ("13050501", "Ventas con tarjeta"))
        self.assertEqual(FormaPago.objects.get(empresa=self.e, nombre="Rappi").cuenta.nombre, "Ventas Rappi")
        self.assertEqual(self.c.post("/api/contabilidad/recaudos/preparar/", {}, format="json").data["creadas"], [])  # no duplica
        # Ventas del día con tarjeta: 1.000.000 por cobrar a la franquicia
        ing = CuentaPUC.objects.get(empresa=self.e, codigo="413502")
        S.contabilizar(self.e, date(2027, 3, 1), Clase.MANUAL, [S.Linea(cuenta=tarjeta.cuenta, debito=D(1000000)),
                                                                 S.Linea(cuenta=ing, credito=D(1000000))], "Ventas tarjeta")
        formas = {f["nombre"]: f["por_cobrar"] for f in self.c.get("/api/contabilidad/recaudos/").data["formas"]}
        self.assertEqual(formas["Tarjetas (datáfono)"], D(1000000))
        # Abono: comisión 2,5 %, IVA de la comisión, retefuente 1,5 %, reteIVA y reteICA
        r = self.c.post("/api/contabilidad/recaudos/abono/", {
            "forma": tarjeta.id, "banco": self.banco.id, "fecha": "2027-03-03", "bruto": 1000000, "comision": 25000,
            "iva_comision": 4750, "retefuente": 15000, "reteiva": 0, "reteica": 4140, "referencia": "Liquidación 123"},
            format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["neto"], D(951110))
        self.assertEqual({f["nombre"]: f["por_cobrar"] for f in r.data["formas"]}["Tarjetas (datáfono)"], 0)
        # Más de lo pendiente no se puede
        r = self.c.post("/api/contabilidad/recaudos/abono/", {"forma": tarjeta.id, "banco": self.banco.id, "bruto": 10},
                        format="json")
        self.assertIn("por cobrar", r.data["error"])
        r = self.c.post("/api/contabilidad/recaudos/abono/", {"forma": tarjeta.id, "banco": tarjeta.cuenta_id, "bruto": 10},
                        format="json")
        self.assertIn("caja o bancos", r.data["error"])
