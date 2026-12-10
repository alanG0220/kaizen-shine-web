"""Tablero de la empresa (datos ficticios)."""
from decimal import Decimal as D

from django.test import TestCase
from django.utils import timezone

from config import pruebas as P
from contabilidad import servicios as S
from contabilidad.models import Clase
from empresas import modulos as M
from empresas import puc
from empresas.models import CuentaPUC
from empresas.tablero import _mes


class TableroTest(TestCase):
    def setUp(self):
        org = P.org()
        self.e = P.empresa(org, "900444555", programa="KAI")
        P.usuario("con", org, accesos=[(self.e, "CON")])
        self.c = P.cliente("con", self.e)

    def test_contable_con_comparativo_y_recordatorios(self):
        M.quitar(self.e, [m for m in M.activos(self.e)])
        M.agregar(self.e, ["CONT"])
        puc.aplicar(self.e)
        caja = CuentaPUC.objects.get(empresa=self.e, codigo="110505")
        ing = CuentaPUC.objects.get(empresa=self.e, codigo="414015")
        gas = CuentaPUC.objects.filter(empresa=self.e, codigo__startswith="5135", movimiento=True).first()
        hoy = timezone.localdate()
        ant, _ = _mes(hoy, 1)
        L = S.Linea
        S.contabilizar(self.e, ant, Clase.MANUAL, [L(cuenta=caja, debito=D(1000)), L(cuenta=ing, credito=D(1000))], "venta ant")
        S.contabilizar(self.e, hoy, Clase.MANUAL, [L(cuenta=caja, debito=D(1500)), L(cuenta=ing, credito=D(1500))], "venta")
        S.contabilizar(self.e, hoy, Clase.MANUAL, [L(cuenta=gas, debito=D(300)), L(cuenta=caja, credito=D(300))], "gasto")
        d = self.c.get("/api/tablero/").data
        k = {x["clave"]: x for x in d["contable"]["kpis"]}
        self.assertEqual((k["ingresos"]["valor"], k["ingresos"]["anterior"], k["ingresos"]["cambio"]), (D(1500), D(1000), 50.0))
        self.assertEqual(k["utilidad"]["valor"], D(1200))
        self.assertEqual(d["contable"]["margen"], 80.0)
        self.assertEqual({s["clave"]: s["valor"] for s in d["contable"]["saldos"]}["disponible"], D(2200))
        self.assertEqual(len(d["contable"]["tendencia"]), 12)
        self.assertNotIn("pos", d)

    def test_sin_modulos(self):
        M.quitar(self.e, [m for m in M.activos(self.e)])
        d = self.c.get("/api/tablero/").data
        self.assertEqual((d["modulos"], "contable" in d, "pos" in d), ([], False, False))
