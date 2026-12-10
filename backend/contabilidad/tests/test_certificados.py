"""Certificados de retención por tercero (datos ficticios)."""
from datetime import date
from decimal import Decimal as D

from django.test import TestCase

from config import pruebas as P
from contabilidad import servicios as S
from contabilidad.models import Clase
from empresas import puc
from empresas.models import CuentaPUC
from terceros.models import Tercero


class CertificadosTest(TestCase):
    def setUp(self):
        org = P.org()
        self.e = P.empresa(org, "900444555", programa="KAI")
        puc.aplicar(self.e)
        P.usuario("con", org, accesos=[(self.e, "CON")])
        self.c = P.cliente("con", self.e)
        cta = lambda c: CuentaPUC.objects.filter(empresa=self.e, codigo__startswith=c, movimiento=True, activa=True).order_by("codigo").first()  # noqa: E731
        self.prov = Tercero.objects.create(nit="900888777", dv="1", nombre="Proveedor Ficticio SAS")
        self.otro = Tercero.objects.create(nit="1020304050", nombre="Persona Ficticia")
        L = S.Linea
        gasto, iva, servicios, honor, reteiva, prov = cta("513595"), cta("240810"), cta("236525"), cta("236515"), cta("2367"), cta("2205")
        S.contabilizar(self.e, date(2025, 3, 10), Clase.CAUSACION, [
            L(cuenta=gasto, debito=D(1000000), tercero=self.prov), L(cuenta=iva, debito=D(190000), tercero=self.prov),
            L(cuenta=servicios, credito=D(40000), tercero=self.prov), L(cuenta=reteiva, credito=D(28500), tercero=self.prov),
            L(cuenta=prov, credito=D(1121500), tercero=self.prov)], "Factura servicios")
        S.contabilizar(self.e, date(2025, 8, 1), Clase.CAUSACION, [
            L(cuenta=gasto, debito=D(2000000), tercero=self.otro), L(cuenta=honor, credito=D(200000), tercero=self.otro),
            L(cuenta=prov, credito=D(1800000), tercero=self.otro)], "Honorarios")
        S.contabilizar(self.e, date(2026, 1, 5), Clase.CAUSACION, [
            L(cuenta=gasto, debito=D(500000), tercero=self.prov), L(cuenta=servicios, credito=D(20000), tercero=self.prov),
            L(cuenta=prov, credito=D(480000), tercero=self.prov)], "Fuera del año")

    def test_fuente_iva_y_detalle(self):
        r = self.c.get("/api/contabilidad/certificados/?tipo=fuente&desde=2025-01-01&hasta=2025-12-31").data
        self.assertEqual(r["total"], D(240000))
        filas = {f["nit"]: f for f in r["terceros"]}
        p = filas["900888777"]
        self.assertEqual((p["base"], p["retenido"], p["conceptos"][0]["concepto"], p["conceptos"][0]["tarifa"]),
                         (D(1000000), D(40000), "Servicios", 4.0))
        self.assertEqual(filas["1020304050"]["conceptos"][0]["tarifa"], 10.0)
        r = self.c.get(f"/api/contabilidad/certificados/?tipo=iva&desde=2025-01-01&hasta=2025-12-31&tercero={self.prov.id}").data
        self.assertEqual((len(r["terceros"]), r["terceros"][0]["base"], r["terceros"][0]["retenido"]), (1, D(190000), D(28500)))
        self.assertEqual(r["retenedor"]["nit"], "900444555")
        self.assertEqual(self.c.get("/api/contabilidad/certificados/?tipo=xx").status_code, 400)
