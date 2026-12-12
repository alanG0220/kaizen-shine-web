"""Liquidación de impuestos desde libros y conciliación acumulada de declaraciones (datos ficticios)."""
from datetime import date
from decimal import Decimal as D

from django.test import TestCase

from config import pruebas as P
from contabilidad import impuestos as IM
from contabilidad import servicios as S
from contabilidad.models import Clase
from empresas import puc
from empresas.models import CuentaPUC
from tareas.models import Obligacion, Responsabilidad, Tarea
from terceros.models import Tercero


class ImpuestosTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900444555", programa="KAI")
        puc.aplicar(self.e)
        P.usuario("con", self.org, accesos=[(self.e, "CON")])
        self.c = P.cliente("con", self.e)
        cta = lambda c: CuentaPUC.objects.filter(empresa=self.e, codigo__startswith=c, movimiento=True, activa=True).order_by("codigo").first()  # noqa: E731
        t = Tercero.objects.create(nit="900888777", nombre="Tercero Ficticio")
        L = S.Linea
        self.banco, ret, iva_gen, iva_desc = cta("111005"), cta("236525"), cta("240805"), cta("240810")
        ingreso, gasto, clientes, prov = cta("414015"), cta("513595"), cta("130505"), cta("2205")
        # Venta con IVA y compra con IVA y retención (marzo)
        S.contabilizar(self.e, date(2026, 3, 5), Clase.MANUAL, [L(cuenta=clientes, debito=D(1190000), tercero=t),
                       L(cuenta=ingreso, credito=D(1000000), tercero=t), L(cuenta=iva_gen, credito=D(190000), tercero=t)], "Venta")
        S.contabilizar(self.e, date(2026, 3, 10), Clase.CAUSACION, [L(cuenta=gasto, debito=D(500000), tercero=t),
                       L(cuenta=iva_desc, debito=D(95000), tercero=t), L(cuenta=ret, credito=D(20000), tercero=t),
                       L(cuenta=prov, credito=D(575000), tercero=t)], "Compra")
        # Pago de la retención de febrero en marzo: no debe restar
        S.contabilizar(self.e, date(2026, 3, 15), Clase.MANUAL, [L(cuenta=ret, debito=D(7000), tercero=t),
                       L(cuenta=self.banco, credito=D(7000))], "Pago retención febrero")

    def test_periodos_de_tareas(self):
        self.assertEqual(IM.periodo("Octubre 2026"), (date(2026, 10, 1), date(2026, 10, 31)))
        self.assertEqual(IM.periodo("Bimestre 5 2026 (sep-oct)"), (date(2026, 9, 1), date(2026, 10, 31)))
        self.assertEqual(IM.periodo("Cuatrimestre 3 2026 (sep-dic)"), (date(2026, 9, 1), date(2026, 12, 31)))
        self.assertEqual(IM.periodo("Año gravable 2026"), (date(2026, 1, 1), date(2026, 12, 31)))
        self.assertEqual([IM.impuesto_de(n) for n in ("Retención en la fuente", "ReteICA Bogotá", "ICA Bogotá bimestral",
                                                      "IVA cuatrimestral", "INC bimestral", "Anticipo SIMPLE", "PILA",
                                                      "Declaración anual consolidada SIMPLE")],
                         ["fuente", "reteica", "ica", "iva", "inc", "simple", None, "simple_anual"])
        self.assertEqual(IM.impuesto_de("Impuesto a comestibles ultraprocesados"), "icui")
        self.assertEqual(IM.impuesto_de("Bebidas azucaradas IBUA"), "ibua")

    def test_liquidacion(self):
        r = self.c.get("/api/contabilidad/impuestos/liquidacion/?impuesto=fuente&desde=2026-03-01&hasta=2026-03-31").data
        self.assertEqual((r["total"], r["a_pagar"]), (D(20000), D(20000)))  # el pago de febrero no resta
        r = self.c.get("/api/contabilidad/impuestos/liquidacion/?impuesto=iva&desde=2026-03-01&hasta=2026-04-30").data
        self.assertEqual(r["total"], D(95000))
        self.assertEqual({x["nombre"]: x["valor"] for x in r["renglones"]}["Ingresos brutos"], D(1000000))
        r = self.c.get("/api/contabilidad/impuestos/liquidacion/?impuesto=ica&desde=2026-03-01&hasta=2026-04-30").data
        self.assertIsNone(r["a_pagar"])
        icui = CuentaPUC.objects.get(empresa=self.e, codigo="249525")
        clientes = CuentaPUC.objects.get(empresa=self.e, codigo="130505")
        S.contabilizar(self.e, date(2026, 4, 2), Clase.MANUAL, [S.Linea(cuenta=clientes, debito=D(20000)),
                       S.Linea(cuenta=icui, credito=D(20000))], "Venta con ICUI")
        r = self.c.get("/api/contabilidad/impuestos/liquidacion/?impuesto=icui&desde=2026-03-01&hasta=2026-04-30").data
        self.assertEqual((r["formulario"], r["total"]), ("340", D(20000)))
        r = self.c.get("/api/contabilidad/impuestos/liquidacion/?impuesto=ica&desde=2026-03-01&hasta=2026-04-30&tarifa=11.04").data
        self.assertEqual(r["a_pagar"], D(11000))  # 11.040 a miles

    def test_conciliacion_acumulada(self):
        resp = Responsabilidad.objects.create(organizacion=self.org, nombre="Impuestos")
        ob = Obligacion.objects.create(responsabilidad=resp, nombre="Retención en la fuente")
        iva = Obligacion.objects.create(responsabilidad=resp, nombre="IVA bimestral")
        Tarea.objects.create(organizacion=self.org, empresa=self.e, obligacion=ob, periodo="Marzo 2026", valor_pagado=D(20000),
                             numero_formulario="3501234567", estado=Tarea.Estado.PAGADA)
        Tarea.objects.create(organizacion=self.org, empresa=self.e, obligacion=iva, periodo="Bimestre 2 2026 (mar-abr)",
                             valor_pagado=D(50000), estado=Tarea.Estado.PAGADA)
        Tarea.objects.create(organizacion=self.org, empresa=self.e, obligacion=ob, periodo="Abril 2026", fecha_limite=date(2026, 5, 12))
        d = self.c.get("/api/contabilidad/impuestos/conciliacion/?anio=2026").data
        filas = {(f["impuesto"], f["periodo"]): f for f in d["filas"]}
        self.assertEqual(filas[("fuente", "Marzo 2026")]["estado"], "Conciliada")
        self.assertEqual(filas[("iva", "Bimestre 2 2026 (mar-abr)")]["estado"], "Diferencia con libros")
        self.assertEqual(filas[("iva", "Bimestre 2 2026 (mar-abr)")]["diferencia"], D(-45000))
        self.assertEqual(filas[("fuente", "Abril 2026")]["estado"], "Vencida sin declarar")
        res = {r["impuesto"]: r for r in d["resumen"]}
        self.assertEqual((res["fuente"]["periodos"], res["fuente"]["alertas"]), (2, 1))


class SimpleTest(TestCase):
    """Anticipo SIMPLE (formulario 2593): ingresos por grupo, descuento de pensión del empleador y borrador PDF."""

    def setUp(self):
        ImpuestosTest.setUp(self)  # mismos datos base, sin repetir sus pruebas
        cta = lambda c: CuentaPUC.objects.filter(empresa=self.e, codigo__startswith=c, movimiento=True, activa=True).order_by("codigo").first()  # noqa: E731
        L = S.Linea
        # Venta de comercio (grupo 2) y aporte a pensión del empleador pagado por planilla
        S.contabilizar(self.e, date(2026, 3, 20), Clase.MANUAL, [L(cuenta=self.banco, debito=D(500000)),
                       L(cuenta=cta("4135"), credito=D(500000))], "Venta de mercancía")
        pension = cta("510570") or CuentaPUC.objects.create(empresa=self.e, codigo="51057001", nombre="Aportes pensión")
        S.contabilizar(self.e, date(2026, 3, 30), Clase.NOMINA, [L(cuenta=pension, debito=D(30000)),
                       L(cuenta=self.banco, credito=D(30000))], "Aportes pensión marzo")

    def casillas(self, r):
        return {x["nombre"].split(".")[0]: x["valor"] for x in r["renglones"] if x["nombre"][:2].isdigit()}

    def test_grupos_descuento_y_total(self):
        r = IM.liquidar(self.e, "simple", date(2026, 3, 1), date(2026, 4, 30), tarifa="4")
        c = self.casillas(r)
        # numeración del 2593 vigente (Resolución DIAN 81 de 2024)
        self.assertEqual((c["30"], c["28"], c["39"], c["41"]), (D(1000000), D(500000), D(1500000), D(1500000)))
        self.assertEqual((c["42"], c["45"], c["47"], c["49"]), (D(60000), D(30000), D(30000), D(30000)))
        self.assertEqual(r["total"], D(30000) + c["43"] + c.get("59", D(0)))
        self.assertTrue(any("más alta" in n for n in r["notas"]))  # varios grupos: art. 908 par. 5
        self.assertTrue(any("antes de presentar" in n for n in r["notas"]))
        self.assertEqual({x["cuenta"]: x["grupo"] for x in r["cuentas_simple"]}, {"4135": 2, "4140": 3})

    def test_grupo_editable_y_pdf(self):
        r = self.c.post("/api/contabilidad/impuestos/grupos-simple/", {"4135": 1}, format="json")
        self.assertEqual(r.data["4135"], 1)
        self.assertEqual(self.c.post("/api/contabilidad/impuestos/grupos-simple/", {"5105": 1}, format="json").status_code, 400)
        self.e.refresh_from_db()
        r = IM.liquidar(self.e, "simple", date(2026, 3, 1), date(2026, 4, 30), tarifa="4")
        self.assertEqual(self.casillas(r)["26"], D(500000))
        pdf = self.c.get("/api/contabilidad/impuestos/liquidacion/?impuesto=simple&desde=2026-03-01&hasta=2026-04-30&tarifa=4&formato=pdf")
        self.assertEqual((pdf.status_code, pdf["Content-Type"]), (200, "application/pdf"))
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        for imp in ("fuente", "iva"):  # todos los impuestos tienen borrador
            r = self.c.get(f"/api/contabilidad/impuestos/liquidacion/?impuesto={imp}&desde=2026-03-01&hasta=2026-03-31&formato=pdf")
            self.assertTrue(r.content.startswith(b"%PDF"))

    def test_tarifa_automatica_y_pension_sin_tarifa(self):
        r = IM.liquidar(self.e, "simple", date(2026, 3, 1), date(2026, 4, 30))
        c = self.casillas(r)
        # grupos 2 y 3 con menos de 1.000 UVT en el bimestre: la más alta es la del grupo 3, 3,1 %
        self.assertTrue(any("36. Tarifa SIMPLE consolidada (3.1 %)" in x["nombre"] for x in r["renglones"]))
        self.assertEqual((c["42"], c["45"]), (D(46500), D(30000)))
        self.assertEqual(IM.tarifa_simple([2], D(16666) * IM._uvt(2026), IM._uvt(2026)), None)  # supera el tope bimestral
        self.assertEqual(IM.tarifa_simple([4], D(7000) * IM._uvt(2026), IM._uvt(2026), "anual"), D("7.3"))

    def test_declaracion_anual_260(self):
        r = IM.liquidar(self.e, "simple_anual", date(2026, 1, 1), date(2026, 12, 31))
        c = self.casillas(r)
        self.assertEqual(r["formulario"], "260")
        self.assertEqual((c["35"], c["33"], c["43"], c["45"]), (D(1000000), D(500000), D(1500000), D(1500000)))
        self.assertEqual((c["46"], c["49"], c["52"]), (D(46500), D(30000), D(30000)))  # 3,1 % anual del grupo 3
        # el anticipo del bimestre mar-abr (16.500) ya cubre el impuesto neto: saldo cero
        self.assertEqual((c["53"], c["56"], c["58"]), (D(16500), D(16500), D(0)))
        pdf = self.c.get("/api/contabilidad/impuestos/liquidacion/?impuesto=simple_anual&desde=2026-01-01&hasta=2026-12-31&formato=pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))
