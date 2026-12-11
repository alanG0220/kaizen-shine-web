"""Consolidado de un grupo (dos restaurantes con un préstamo entre ellos) y tableros por rol. Datos ficticios."""
from datetime import date
from decimal import Decimal as D

from django.test import TestCase

from config import pruebas as P
from contabilidad import servicios as S
from empresas.models import CuentaPUC
from terceros.models import Tercero


class ConsolidadoTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.a = P.empresa(self.org, "900000001", "Restaurante Norte Ficticio", programa="KAI")
        self.b = P.empresa(self.org, "900000002", "Restaurante Sur Ficticio", programa="KAI")
        ta = Tercero.objects.create(nit="900000001", nombre="Restaurante Norte Ficticio")
        tb = Tercero.objects.create(nit="900000002", nombre="Restaurante Sur Ficticio")
        cliente = Tercero.objects.create(nit="800000099", nombre="Cliente Ficticio")
        c = lambda e, codigo: CuentaPUC.objects.create(empresa=e, codigo=codigo, nombre=codigo)  # noqa: E731
        L = lambda cuenta, d=0, cr=0, **kw: S.Linea(cuenta=cuenta, debito=D(d), credito=D(cr), **kw)  # noqa: E731
        f = date(2026, 12, 5)
        # Ventas de cada uno
        S.contabilizar(self.a, f, "MAN", [L(c(self.a, "110505"), d=1000), L(c(self.a, "414005"), cr=1000, tercero=cliente)], "Ventas")
        S.contabilizar(self.b, f, "MAN", [L(c(self.b, "110505"), d=600), L(c(self.b, "414005"), cr=600, tercero=cliente)], "Ventas")
        # Norte le presta 300 a Sur (recíprocas: 138095 en Norte, 238095 en Sur)
        S.contabilizar(self.a, f, "MAN", [L(c(self.a, "138095"), d=300, tercero=tb), L(CuentaPUC.objects.get(empresa=self.a, codigo="110505"), cr=300)], "Préstamo")
        S.contabilizar(self.b, f, "MAN", [L(CuentaPUC.objects.get(empresa=self.b, codigo="110505"), d=300), L(c(self.b, "238095"), cr=300, tercero=ta)], "Préstamo")
        P.usuario("adm", self.org, admin_org=True)
        self.cli = P.cliente("adm", self.a)

    def test_consolida_y_elimina_reciprocas(self):
        r = self.cli.get("/api/contabilidad/consolidado/", {"empresas": f"{self.a.id},{self.b.id}", "desde": "2026-12-01",
                                                            "hasta": "2026-12-31", "nivel": "4"}).data
        self.assertEqual(r["resumen"]["ingresos"]["consolidado"], D("1600"))
        self.assertEqual(r["resumen"]["utilidad"]["consolidado"], D("1600"))
        self.assertEqual(r["resumen"]["activos"]["consolidado"], D("1900"))  # caja 700 + 900, más el préstamo de 300
        self.assertEqual(len(r["reciprocas"]), 2)
        self.assertEqual(r["diferencias_reciprocas"], [])
        r = self.cli.get("/api/contabilidad/consolidado/", {"empresas": f"{self.a.id},{self.b.id}", "desde": "2026-12-01",
                                                            "hasta": "2026-12-31", "nivel": "4", "eliminar": "1"}).data
        self.assertEqual((r["resumen"]["activos"]["consolidado"], r["resumen"]["pasivos"]["consolidado"]), (D("1600"), D("0")))

    def test_no_consolida_empresas_ajenas(self):
        otra = P.empresa(P.org("Otra Ficticia", nit="900000099"), "900000003", "Ajena", programa="KAI")
        r = self.cli.get("/api/contabilidad/consolidado/", {"empresas": f"{self.a.id},{otra.id}"})
        self.assertEqual(r.status_code, 400)

    def test_tableros(self):
        r = self.cli.get("/api/tableros/", {"rol": "gerente"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("flujo", r.data)
        self.assertEqual(self.cli.get("/api/tableros/", {"rol": "restaurantero"}).status_code, 200)
        self.assertEqual(self.cli.get("/api/tableros/", {"rol": "cajero"}).status_code, 200)
        c = self.cli.get("/api/tableros/contador/").data
        self.assertEqual({f["empresa"] for f in c["empresas"]}, {"Restaurante Norte Ficticio", "Restaurante Sur Ficticio"})
