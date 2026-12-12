"""Informe gerencial en Excel desde los libros. Datos ficticios."""
from datetime import date
from decimal import Decimal as D
from io import BytesIO

from django.test import TestCase
from openpyxl import load_workbook

from config import pruebas as P
from contabilidad import informe_gerencial as IG
from contabilidad import servicios as S
from empresas.models import CuentaPUC
from terceros.models import Tercero


class InformeGerencialTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", programa="KAI")
        c = lambda codigo, nombre: CuentaPUC.objects.create(empresa=self.e, codigo=codigo, nombre=nombre)  # noqa: E731
        self.banco, self.clientes = c("11100501", "Banco ficticio"), c("13050501", "Clientes")
        self.ventas, self.costo = c("41350101", "Comercio"), c("61350501", "Costo mercancía")
        self.flete, self.inv = c("61350502", "Transporte entregas"), c("14350101", "Mercancías")
        self.cap = c("31050501", "Capital")
        self.pj = Tercero.objects.create(nit="900000777", nombre="Transportes Ficticios SAS", tipo_persona="1")
        self.pn = Tercero.objects.create(nit="1000000777", nombre="Conductor Ficticio", tipo_persona="2")
        L = S.Linea
        S.contabilizar(self.e, date(2025, 12, 31), "INI", [L(cuenta=self.banco, debito=D(1000)), L(cuenta=self.cap, credito=D(1000))], "Inicio")
        for mes, venta in ((3, 1000), (10, 2000)):
            S.contabilizar(self.e, date(2025, mes, 15), "MAN", [L(cuenta=self.clientes, debito=D(venta // 2)),
                           L(cuenta=self.ventas, credito=D(venta // 2))], "Venta 2025")
            S.contabilizar(self.e, date(2026, mes, 15), "MAN", [L(cuenta=self.clientes, debito=D(venta)),
                           L(cuenta=self.ventas, credito=D(venta))], "Venta 2026")
        S.contabilizar(self.e, date(2026, 10, 20), "MAN", [L(cuenta=self.costo, debito=D(1800)), L(cuenta=self.flete, debito=D(300), tercero=self.pj),
                       L(cuenta=self.flete, debito=D(100), tercero=self.pn), L(cuenta=self.banco, credito=D(2200))], "Costos")

    def test_partes(self):
        corte = date(2026, 10, 31)
        d = IG.comparativo(self.e, corte)
        self.assertEqual(d["ingresos"], D(3000))
        neta = next(u for u in d["utilidades"] if "NETA" in u["nombre"])
        self.assertEqual((neta["total"], neta["meses"][9]), (D(800), D(-200)))
        va = IG.ventas_anuales(self.e, corte, D("10"))
        self.assertEqual([f["anio"] for f in va["filas"]], [2025, 2026])
        self.assertEqual(va["comparacion"]["variacion_pct"][2], D(1))  # marzo: 1.000 vs 500
        self.assertEqual(va["comparacion"]["meta"][9], D(1100))
        t = IG.cuenta_por_tercero(self.e, corte)  # detecta la cuenta de transporte por su nombre
        self.assertEqual(([x["valor"] for x in t["juridicas"]], [x["valor"] for x in t["naturales"]], t["total"]), ([D(300)], [D(100)], D(400)))
        ind = IG.indicadores(self.e, corte)
        self.assertEqual(ind["totales"]["activo"], D(1000 - 2200 + 1500 + 3000))  # banco + clientes de 2025 y 2026
        crec = next(x for x in ind["indicadores"] if x["nombre"] == "Crecimiento de ventas")
        self.assertEqual(crec["valor"], D(1))  # 3.000 vs 1.500

    def test_excel_y_api(self):
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        r = P.cliente("conta", self.e).get("/api/contabilidad/informe-gerencial/", {"corte": "2026-10-31", "meta": "12"})
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(BytesIO(r.content))
        self.assertEqual(len(wb.sheetnames), 6)
        self.assertEqual(wb["1. Comparativo"]["A1"].value, self.e.razon_social)
