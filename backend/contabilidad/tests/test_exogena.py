"""Exógena nacional y distrital desde la contabilidad (datos ficticios)."""
import io
from datetime import date
from decimal import Decimal as D

import openpyxl
from django.test import TestCase

from config import pruebas as P
from contabilidad import servicios as S
from contabilidad.exogena import generar
from contabilidad.models import Clase
from empresas import puc
from empresas.models import CuentaPUC
from terceros.models import Tercero


class ExogenaTest(TestCase):
    def setUp(self):
        org = P.org()
        self.e = P.empresa(org, "900444555", programa="KAI")
        puc.aplicar(self.e)
        P.usuario("con", org, accesos=[(self.e, "CON")])
        self.c = P.cliente("con", self.e)
        cta = lambda c: CuentaPUC.objects.filter(empresa=self.e, codigo__startswith=c, movimiento=True, activa=True).order_by("codigo").first()  # noqa: E731
        self.juridica = Tercero.objects.create(nit="900888777", dv="1", nombre="Proveedor Ficticio SAS", tipo_persona="1", municipio="11001")
        self.natural = Tercero.objects.create(nit="1020304050", nombre="ANA MARIA PEREZ GOMEZ", tipo_persona="2")
        self.pequeno = Tercero.objects.create(nit="1030405060", nombre="Tienda Pequeña", tipo_persona="2")
        cliente = Tercero.objects.create(nit="800111222", dv="3", nombre="Cliente Ficticio SAS", tipo_persona="1")
        L = S.Linea
        S.contabilizar(self.e, date(2026, 2, 1), Clase.CAUSACION, [
            L(cuenta=cta("513595"), debito=D(2000000), tercero=self.juridica), L(cuenta=cta("240810"), debito=D(380000), tercero=self.juridica),
            L(cuenta=cta("236525"), credito=D(80000), tercero=self.juridica), L(cuenta=cta("2205"), credito=D(2300000), tercero=self.juridica)], "Servicio")
        S.contabilizar(self.e, date(2026, 3, 1), Clase.CAUSACION, [
            L(cuenta=cta("511025"), debito=D(3000000), tercero=self.natural), L(cuenta=cta("236515"), credito=D(300000), tercero=self.natural),
            L(cuenta=cta("2205"), credito=D(2700000), tercero=self.natural)], "Honorarios")
        S.contabilizar(self.e, date(2026, 4, 1), Clase.CAUSACION, [
            L(cuenta=cta("519530"), debito=D(50000), tercero=self.pequeno), L(cuenta=cta("110505"), credito=D(50000))], "Papelería")
        S.contabilizar(self.e, date(2026, 5, 1), Clase.MANUAL, [
            L(cuenta=cta("130505"), debito=D(5950000), tercero=cliente), L(cuenta=cta("414015"), credito=D(5000000), tercero=cliente),
            L(cuenta=cta("240805"), credito=D(950000), tercero=cliente)], "Venta")

    def test_formatos_y_cuantias_menores(self):
        _, s = generar(self.e, 2026)
        f1001 = {(r["concepto"], r["tercero"].nit if r["tercero"] else "222222222"): r["valores"] for r in s["1001"]}
        self.assertEqual(f1001[("5004", "900888777")][0], D(2000000))
        self.assertEqual(f1001[("5004", "900888777")][4], D(80000))
        self.assertEqual(f1001[("5002", "1020304050")][4], D(300000))
        self.assertEqual(f1001[("5016", "222222222")][0], D(50000))  # menos de $100.000: cuantías menores
        self.assertEqual(s["1005"][0]["valores"][0], D(380000))
        self.assertEqual(s["1006"][0]["valores"][0], D(950000))
        self.assertEqual(s["1007"][0]["valores"][0], D(5000000))
        self.assertEqual({r["tercero"].nit: r["valores"][0] for r in s["1008"]}["800111222"], D(5950000))
        self.assertEqual({r["tercero"].nit: r["valores"][0] for r in s["1009"]}["900888777"], D(2300000))

    def test_api_excel_y_configuracion(self):
        r = self.c.get("/api/contabilidad/exogena/?anio=2026").data
        self.assertIn("1001", [f["formato"] for f in r["formatos"]])
        self.assertFalse(r["validada"])
        x = self.c.get("/api/contabilidad/exogena/?anio=2026&formato=xlsx&solo=1001")
        ws = openpyxl.load_workbook(io.BytesIO(x.content))["1001"]
        filas = list(ws.iter_rows(values_only=True))
        self.assertEqual(filas[2][:3], ("Concepto", "Tipo de documento", "Número de identificación"))
        natural = next(f for f in filas[3:] if f[2] == "1020304050")
        self.assertEqual((natural[1], natural[4], natural[5], natural[6]), ("13", "PEREZ", "GOMEZ", "ANA"))
        conf = self.c.get("/api/contabilidad/exogena/configuracion/").data
        mapeo = [m for m in conf["mapeo"] if m["prefijo"] != "5135"] + [{"formato": "1001", "prefijo": "5135", "concepto": "5016"}]
        r = self.c.put("/api/contabilidad/exogena/configuracion/", {"mapeo": mapeo, "validar": True}, format="json")
        self.assertTrue(r.data["validada_por"])
        _, s = generar(self.e, 2026)
        self.assertIn(("5016", "900888777"), {(x["concepto"], x["tercero"].nit if x["tercero"] else "") for x in s["1001"]})
        self.assertEqual(self.c.put("/api/contabilidad/exogena/configuracion/", {"mapeo": [{"formato": "1001", "prefijo": "x", "concepto": "1"}]},
                                    format="json").status_code, 400)
