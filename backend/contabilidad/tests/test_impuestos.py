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
                                                      "IVA cuatrimestral", "INC bimestral", "Anticipo SIMPLE", "PILA")],
                         ["fuente", "reteica", "ica", "iva", "inc", "simple", None])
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
