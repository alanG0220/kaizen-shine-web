"""Auditoría estricta del mes con datos ficticios: banco negativo, pago en efectivo sobre 100 UVT y bloqueo del cierre."""
from datetime import date
from decimal import Decimal as D

from django.test import TestCase

from config import pruebas as P
from contabilidad import servicios as S
from contabilidad.auditoria import auditar
from empresas.models import CuentaPUC
from terceros.models import Tercero


class AuditoriaTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", programa="KAI")
        c = lambda codigo, nombre: CuentaPUC.objects.create(empresa=self.e, codigo=codigo, nombre=nombre)  # noqa: E731
        self.caja, self.banco = c("110505", "Caja general"), c("111005", "Banco ficticio")
        self.ingreso, self.gasto, self.bancarios = c("414005", "Ventas"), c("513505", "Aseo"), c("530505", "Gastos bancarios")
        self.dep = c("159205", "Depreciación acumulada (CR)")
        self.equipo = c("152405", "Equipo de oficina")
        self.pro = Tercero.objects.create(nit="800000020", nombre="Proveedor Ficticio")
        L = lambda cuenta, d=0, cr=0, **kw: S.Linea(cuenta=cuenta, debito=D(d), credito=D(cr), **kw)  # noqa: E731
        f = date(2026, 11, 10)
        S.contabilizar(self.e, f, "MAN", [L(self.caja, d=20_000_000), L(self.ingreso, cr=20_000_000)], "Ventas en efectivo")
        S.contabilizar(self.e, f, "MAN", [L(self.gasto, d=6_000_000, tercero=self.pro), L(self.caja, cr=6_000_000)], "Pago en efectivo")
        S.contabilizar(self.e, f, "MAN", [L(self.bancarios, d=50_000), L(self.caja, cr=50_000)], "Comisión bancaria contra caja")
        S.contabilizar(self.e, f, "MAN", [L(self.gasto, d=1_000_000, tercero=self.pro), L(self.banco, cr=1_000_000)], "Pago sin fondos")
        S.contabilizar(self.e, f, "MAN", [L(self.equipo, d=500_000), L(self.dep, cr=100_000), L(self.caja, cr=400_000)], "Equipo")
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        P.usuario("admin", self.org, admin_org=True)

    def test_hallazgos(self):
        a = auditar(self.e, 2026, 11)
        reglas = {h["regla"]: h for h in a["hallazgos"]}
        self.assertIn("banco_negativo", reglas)
        self.assertEqual(reglas["efectivo_771_5"]["gravedad"], "CRITICO")  # 6.000.000 > 100 UVT (5.237.400)
        self.assertIn("caja_puente", reglas)
        self.assertIn("caja_alta", reglas)  # 13.550.000 en caja > 100 UVT
        self.assertNotIn("naturaleza", reglas)  # la depreciación acumulada es crédito por naturaleza
        self.assertEqual(a["errores"], [])

    def test_cierre_bloqueado_y_justificado(self):
        r = P.cliente("conta", self.e).post("/api/contabilidad/periodos/", {"anio": 2026, "mes": 11}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("hallazgos críticos", str(r.data))
        adm = P.cliente("admin", self.e)
        r = adm.post("/api/contabilidad/periodos/", {"anio": 2026, "mes": 11, "justificacion": "corto"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = adm.post("/api/contabilidad/periodos/", {"anio": 2026, "mes": 11, "justificacion":
                                                     "Sobregiro autorizado por el banco; pago en efectivo ya reclasificado como no deducible."},
                     format="json")
        self.assertEqual(r.data["cerrado"], True)
        from actividad.models import Evento

        self.assertTrue(Evento.objects.filter(detalle__contains="Justificación: Sobregiro autorizado").exists())

    def test_api(self):
        r = P.cliente("conta", self.e).get("/api/contabilidad/auditoria/", {"anio": 2026, "mes": 11})
        self.assertGreaterEqual(r.data["criticos"], 2)
