"""Estados financieros, balance por terceros y libros (datos ficticios)."""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from config import pruebas as P
from contabilidad import estados as EF
from contabilidad import libros as L
from contabilidad import servicios as S
from contabilidad.models import Clase
from empresas import puc
from empresas.models import CuentaPUC
from terceros.models import Tercero

D = Decimal


class EstadosTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900777888", programa="KAI")
        puc.aplicar(self.e)
        P.usuario("con", self.org, accesos=[(self.e, "CON")])
        self.c = P.cliente("con", self.e)
        k = lambda codigo: CuentaPUC.objects.get(empresa=self.e, codigo=codigo)  # noqa: E731
        self.k = k
        self.cli1 = Tercero.objects.create(nit="800000011", nombre="Cliente Uno")
        self.cli2 = Tercero.objects.create(nit="800000022", nombre="Cliente Dos")
        L_ = S.Linea
        # 2026: aporte de capital y una venta con costo (sin cierre)
        S.contabilizar(self.e, date(2026, 1, 2), Clase.MANUAL, [L_(cuenta=k("111005"), debito=D(1000)),
                                                                 L_(cuenta=k("310505"), credito=D(1000))], "Capital")
        S.contabilizar(self.e, date(2026, 6, 10), Clase.MANUAL, [L_(cuenta=k("130505"), debito=D(300), tercero=self.cli1),
                                                                  L_(cuenta=k("413502"), credito=D(300))], "Venta 2026")
        # 2027: ventas a dos clientes, gasto y costo
        S.contabilizar(self.e, date(2027, 1, 15), Clase.MANUAL, [L_(cuenta=k("130505"), debito=D(500), tercero=self.cli1),
                                                                  L_(cuenta=k("413502"), credito=D(500))], "Venta 1")
        S.contabilizar(self.e, date(2027, 2, 20), Clase.MANUAL, [L_(cuenta=k("130505"), debito=D(200), tercero=self.cli2),
                                                                  L_(cuenta=k("413502"), credito=D(200))], "Venta 2")
        S.contabilizar(self.e, date(2027, 2, 21), Clase.MANUAL, [L_(cuenta=k("613502"), debito=D(250)),
                                                                  L_(cuenta=k("519530"), debito=D(50)),
                                                                  L_(cuenta=k("111005"), credito=D(300))], "Costo y gasto")

    def test_situacion_cuadra_aunque_no_se_haya_cerrado(self):
        s = EF.situacion(self.e, date(2027, 2, 28), nivel=4)
        self.assertTrue(s["cuadra"], s["totales"])
        self.assertEqual(s["totales"]["activo"], D(1000 + 300 + 500 + 200 - 300))
        nombres = [x["nombre"] for x in s["secciones"]["patrimonio"]["lineas"]]
        self.assertTrue(any("años anteriores" in n for n in nombres))      # los 300 de 2026
        self.assertEqual(s["resultado_ejercicio"], D(700 - 300))           # 2027: 700 − 250 − 50
        self.assertEqual(s["secciones"]["activo_corriente"]["lineas"][0]["codigo"], "11")

    def test_resultados_y_comparativo(self):
        r = EF.estados(self.e, date(2027, 2, 28))
        u = r["resultados"]["utilidades"]
        self.assertEqual((u["bruta"], u["operacional"], u["neta"]), (D(450), D(400), D(400)))
        self.assertEqual(r["resultados_anterior"]["utilidades"]["neta"], D(0))  # ene-feb 2026 no tuvo resultados
        self.assertTrue(r["situacion_anterior"]["cuadra"])
        # la situación se compara con el cierre del año anterior (31/12/2026), que ya incluye los 300 de 2026
        self.assertEqual(r["situacion_anterior"]["corte"], date(2026, 12, 31))
        self.assertEqual(r["situacion_anterior"]["totales"]["activo"], D(1300))
        resp = self.c.get("/api/contabilidad/estados-financieros/", {"corte": "2027-02-28", "nivel": 6})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.c.get("/api/contabilidad/estados-financieros/", {"corte": "2027-02-28", "formato": "xlsx"}).status_code, 200)

    def test_mes_a_mes_y_nivel_auxiliar(self):
        r = self.c.get("/api/contabilidad/estados-financieros/", {"desde": "2027-01-01", "corte": "2027-02-28", "vista": "mensual", "nivel": 8}).data
        self.assertEqual([m["etiqueta"] for m in r["meses"]], ["Ene 2027", "Feb 2027"])
        u = r["resultados"]["utilidades"]
        self.assertEqual(u["neta"], [D(500), D(-100), D(400)])  # enero, febrero y total del periodo
        self.assertEqual(r["situacion"]["totales"]["activo"], [D(1000 + 300 + 500), D(1000 + 300 + 500 + 200 - 300)])
        self.assertFalse(any(r["situacion"]["totales"]["diferencia"]))  # cada mes cuadra
        ventas = r["resultados"]["secciones"]["ingresos_operacionales"]["lineas"][0]
        self.assertEqual(ventas["valores"], [D(500), D(200), D(700)])
        self.assertEqual(ventas["cuentas"][0]["codigo"], "413502")  # detalle al nivel de la cuenta de movimiento
        x = self.c.get("/api/contabilidad/estados-financieros/", {"desde": "2027-01-01", "corte": "2027-02-28", "vista": "mensual", "formato": "xlsx"})
        self.assertEqual(x.status_code, 200)

    def test_balance_por_terceros_y_niveles(self):
        filas, _ = S.balance_prueba(self.e, date(2027, 1, 1), date(2027, 2, 28), 4, por_tercero=True)
        cxc = next(f for f in filas if f["codigo"] == "1305")
        self.assertEqual({t["nombre"]: t["saldo_final"] for t in cxc["terceros"]}, {"Cliente Uno": D(800), "Cliente Dos": D(200)})
        self.assertEqual(cxc["terceros"][0]["saldo_anterior"] + cxc["terceros"][1]["saldo_anterior"], D(300))
        r = self.c.get("/api/contabilidad/balance/", {"desde": "2027-01-01", "hasta": "2027-02-28", "nivel": 2, "por_tercero": 1})
        self.assertTrue(r.data["cuadra"])
        self.assertEqual(self.c.get("/api/contabilidad/balance/", {"hasta": "2027-02-28", "formato": "xlsx", "por_tercero": 1}).status_code, 200)

    def test_auxiliar_por_mes_tercero_y_mes_tercero(self):
        d, h = date(2027, 1, 1), date(2027, 2, 28)
        por_mes = L.auxiliar_agrupado(self.e, "1305", d, h, "mes")
        self.assertEqual([(f["mes"], f["saldo_inicial"], f["saldo_final"]) for f in por_mes["filas"]],
                         [("2027-01", D(300), D(800)), ("2027-02", D(800), D(1000))])
        por_t = L.auxiliar_agrupado(self.e, "1305", d, h, "tercero")
        self.assertEqual({f["tercero"]: (f["saldo_inicial"], f["saldo_final"]) for f in por_t["filas"]},
                         {"Cliente Uno": (D(300), D(800)), "Cliente Dos": (D(0), D(200))})
        ambos = L.auxiliar_agrupado(self.e, "1305", d, h, "mes_tercero")
        self.assertEqual(len(ambos["filas"]), 2)
        r = self.c.get("/api/contabilidad/libros/auxiliar/", {"cuenta": "13", "desde": "2027-01-01", "hasta": "2027-02-28",
                                                              "agrupar": "mes_tercero", "formato": "xlsx"})
        self.assertEqual(r.status_code, 200)

    def test_mayor_y_diario(self):
        m = L.mayor_y_balances(self.e, 2027, 4)
        caja = next(c for c in m["cuentas"] if c["cuenta"] == "1110")
        self.assertEqual([(x["mes"], x["saldo_inicial"], x["saldo_final"]) for x in caja["meses"][:3]],
                         [(1, D(1000), D(1000)), (2, D(1000), D(700)), (3, D(700), D(700))])
        self.assertEqual(len(caja["meses"]), 12)  # con saldo, aparece todos los meses
        dia = L.diario(self.e, date(2027, 1, 1), date(2027, 2, 28))
        self.assertTrue(all(b["debitos"] == b["creditos"] for b in dia["bloques"]))
        for tipo in ("mayor", "diario"):
            self.assertEqual(self.c.get(f"/api/contabilidad/libros/{tipo}/", {"anio": 2027, "desde": "2027-01-01",
                                                                             "hasta": "2027-02-28", "formato": "xlsx"}).status_code, 200)
        self.assertEqual(self.c.get("/api/contabilidad/libros/otro/").status_code, 404)
