"""Ventas de otros POS (Gama, SoftRestaurant, Intuipos) desde sus reportes diarios. Datos ficticios."""
import io
from datetime import datetime
from decimal import Decimal

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from contabilidad.models import Comprobante, Movimiento
from empresas import puc
from empresas.models import CuentaPUC

NIT = "900444555"


def xlsx(filas, nombre="reporte.xlsx"):
    wb = openpyxl.Workbook()
    for f in filas:
        wb.active.append(f)
    b = io.BytesIO()
    wb.save(b)
    return SimpleUploadedFile(nombre, b.getvalue())


def gama(nit=f"{NIT} - 1"):
    return xlsx([["Razón social", "Restaurante Ficticio SAS", None, "Fecha", "2026-12-05"], ["Nit", nit],
                 [], ["Reporte Ventas por Punto"],
                 ["Fecha", "Punto", "Venta Bruta", "Descuento", "Venta Neta", "Impuesto", "Total", "Propina", "Servicio Domicilio", "Total Facturado"],
                 ["2026-11-01", "Sede Ficticia", 1000000, 0, 1000000, 80000, 1080000, 100000, 0, 1180000],
                 ["2026-11-02", "Sede Ficticia", 500000, 0, 500000, 40000, 540000, 0, 0, 540000],
                 ["Totales", None, 1500000, 0, 1500000, 120000, 1620000, 100000, 0, 1720000]])


def soft():
    return xlsx([["REPORTE DE VENTAS POR DÍA SIN IMPUESTOS"], ["PIZZERIA FICTICIA"], [f"FICTICIA SAS  RFC: {NIT}1"], ["CRA 1"],
                 ["FECHA", "ALIMENTOS", "BEBIDAS", "OTROS", "CORTESÍAS", "DESCUENTOS", "VENTABRUTA", "IVA", "TOTAL", "PROPINA"],
                 [datetime(2026, 11, 1), 800000, 250000, 0, 20000, 30000, 1000000, 80000, 1080000, 90000]],
                "ventas.xls")  # .xlsx con extensión .xls, como lo exporta el POS


def intuipos():
    dias = ["Dia ->", None, 20261101, 20261102]
    f = lambda etiqueta, a, b: [None, None, etiqueta, None, a, b]  # noqa: E731
    return xlsx([["REPORTE MATRIZ DE CAJA X DIA"], ["Empresa:", "FICTICIA SAS"], ["Punto de venta:", "SEDE CENTRO"],
                 [None, "Pto de Venta", *dias], f("Base", 1010000, 0), f("Descuentos", 10000, 0), f("Sub-Total", 1000000, 0),
                 f("Impuestos", 80000, 0), f("Total Ventas", 1080000, 0), f("Recargos domicilios", 0, 0),
                 f("Bonos ( (+) x 3ros)", 0, 0), f("PAGOS", None, None), f("Total Pagos", 1180000, 0), f("Propina", 100000, 0), [],
                 [None, "Id Tipo Pago", "Tipo de pago", None, 20261101, 20261102],
                 [None, 1, "EFECTIVO CAJA", None, 300000, None], [None, 2, "TCREDITO", None, 500000, None],
                 [None, 70, "CxC RAPPI", None, 200000, None], [None, 83, "NEQUI", None, 180000, None],
                 [None, "", "TOTALES =", None, 1180000, 0]])


class VentasExternasTest(TestCase):
    def setUp(self):
        org = P.org()
        self.e = P.empresa(org, NIT, programa="KAI")
        puc.aplicar(self.e)
        P.usuario("con", org, accesos=[(self.e, "CON")])
        P.usuario("aux", org, accesos=[(self.e, "AUX")])
        self.c = P.cliente("con", self.e)
        self.url = "/api/contabilidad/ventas-externas/importar/"

    def saldo(self, codigo):
        movs = Movimiento.objects.filter(comprobante__empresa=self.e, cuenta__codigo=codigo, comprobante__estado="CON")
        return sum(m.debito - m.credito for m in movs)

    def test_gama_sin_formas_de_pago_y_sin_duplicar(self):
        r = self.c.post(self.url, {"archivo": gama()}, format="multipart").data
        self.assertEqual((r["sistema"], r["punto"], r["errores"], len(r["dias"])), ("GAMA", "Sede Ficticia", [], 2))
        self.assertTrue(any("por identificar" in a for a in r["avisos"]))
        r = self.c.post(self.url, {"archivo": gama(), "registrar": "1"}, format="multipart").data
        self.assertEqual(r["registrados"], 2, r["errores"])
        self.assertEqual(self.saldo("13050501"), Decimal("1720000"))  # por identificar medio de pago
        self.assertEqual(self.saldo("414015"), Decimal("-1500000"))
        self.assertEqual(self.saldo("240825"), Decimal("-120000"))
        self.assertEqual(self.saldo("281505"), Decimal("-100000"))
        r = self.c.post(self.url, {"archivo": gama(), "registrar": "1"}, format="multipart").data
        self.assertEqual((r["registrados"], r["ya_registrados"]), (0, 2))
        self.assertEqual(Comprobante.objects.filter(empresa=self.e, clase="POS").count(), 2)

    def test_nit_de_otra_empresa_no_se_carga(self):
        r = self.c.post(self.url, {"archivo": gama("800999111 - 2"), "registrar": "1"}, format="multipart").data
        self.assertIn("800999111", r["errores"][0])
        self.assertEqual(r["registrados"], 0)

    def test_soft_xlsx_con_extension_xls_y_descuentos(self):
        conf = self.c.get("/api/contabilidad/ventas-externas/SOFT/").data  # 417505 viene en el PUC y queda configurada sola
        self.assertEqual((conf["cuenta_descuentos"]["codigo"], conf["cuenta_descuentos"]["nombre"]), ("417505", "Descuentos en ventas"))
        r = self.c.post(self.url, {"archivo": soft(), "registrar": "1"}, format="multipart").data
        self.assertEqual((r["sistema"], r["registrados"]), ("SOFT", 1), r["errores"])
        self.assertTrue(any("Cortesías" in a for a in r["dias"][0]["avisos"]))
        self.assertEqual(self.saldo("414015"), Decimal("-1030000"))  # 1.000.000 neto + 30.000 de descuento
        self.assertEqual(self.saldo("417505"), Decimal("30000"))
        self.assertEqual(self.saldo("13050501"), Decimal("1170000"))

    def test_intuipos_con_formas_de_pago(self):
        self.c.post("/api/contabilidad/recaudos/preparar/", {}, format="json")  # auxiliares 1305 de tarjetas y Rappi
        r = self.c.post(self.url, {"archivo": intuipos()}, format="multipart").data
        self.assertEqual((r["sistema"], len(r["dias"])), ("INTU", 1), r["errores"])
        formas = {f["nombre"]: f["cuenta"] for f in r["formas"]}
        self.assertTrue(formas["EFECTIVO CAJA"].startswith("110505"))
        self.assertIn("Ventas con tarjeta", formas["TCREDITO"])
        self.assertIn("Ventas Rappi", formas["CxC RAPPI"])
        self.assertEqual(formas["NEQUI"], "11100501 Nequi")  # la auxiliar se crea sola
        self.assertIn("11100501 Nequi", r["creadas"])
        r = self.c.post(self.url, {"archivo": intuipos(), "registrar": "1"}, format="multipart").data
        self.assertEqual(r["registrados"], 1, r["errores"])
        self.assertEqual(self.saldo("13050501"), Decimal("500000"))
        self.assertEqual(self.saldo("11100501"), Decimal("180000"))
        self.assertEqual(self.saldo("414015"), Decimal("-1010000"))  # bruto; el descuento va a 417505
        self.assertEqual(self.saldo("417505"), Decimal("10000"))

    def test_crea_lo_que_el_proceso_necesita(self):
        r = self.c.post(self.url, {"archivo": gama()}, format="multipart").data
        self.assertIn("13050501 Ventas POS por identificar medio de pago", r["creadas"])
        conf = self.c.get("/api/contabilidad/ventas-externas/GAMA/").data
        self.assertEqual(conf["cuenta_por_identificar"]["codigo"], "13050501")
        from contabilidad.ventas_externas import sugerir_forma
        creadas = []
        self.assertEqual(sugerir_forma(self.e, "BONOS", creadas).nombre, "Bonos de regalo")
        self.assertEqual(sugerir_forma(self.e, "CxC DIDI FOOD", creadas).nombre, "Ventas DiDi")
        self.assertEqual(sugerir_forma(self.e, "QR PAGO", creadas).codigo, "111005")  # su única cuenta de bancos
        bco = sugerir_forma(self.e, "NEQUI", creadas)
        self.assertIsNone(sugerir_forma(self.e, "QR PAGO", creadas))  # 111005 ya tiene auxiliares y solo está Nequi: no se adivina
        from empresas.puc import crear_auxiliar
        crear_auxiliar(self.e, "111005", "Banco Ficticio")
        self.assertEqual(sugerir_forma(self.e, "QR PAGO", creadas).nombre, "Banco Ficticio")
        self.assertEqual(bco.nombre, "Nequi")
        from facturacion_electronica.contable import sugerir_cuentas
        self.assertEqual(sugerir_cuentas(self.e)["cuenta_devoluciones"].codigo, "417510")

    def test_permisos_y_cuenta_de_propinas(self):
        aux = P.cliente("aux", self.e)
        self.assertEqual(aux.post(self.url, {"archivo": gama()}, format="multipart").status_code, 403)
        caja = CuentaPUC.objects.get(empresa=self.e, codigo="110505")
        r = self.c.patch("/api/contabilidad/ventas-externas/GAMA/", {"cuenta_propinas": caja.id}, format="json")
        self.assertIn("28", r.data["error"])
        r = self.c.post(self.url, {"archivo": SimpleUploadedFile("x.xls", b"\xd0\xcf\x11\xe0viejo")}, format="multipart")
        self.assertIn(".xlsx", r.data["error"])


def siigo_pos():
    cab = ["Turno", "Fecha y hora", "Nro. de comprobante", "Tipo de comprobante", "Estado", "Nro. de identificación", "Cliente",
           "Vendedor", "Efectivo", "Tarjetas", "Pagos en línea", "Otros", "Crédito", "Devoluciones POS", "Total"]
    return xlsx([["Reporte de ventas"], [], ["RESTAURANTE FICTICIO SAS"], [NIT], ["De noviembre 01 2026 a noviembre 02 2026"],
                 ["Caja: Caja ficticia"], cab,
                 [2, "02/11/2026 13:10", "FV-1-3", "Factura de venta", "Aprobado", 222222222222, "Consumidor Final", "Vendedor", 0, 216000, 0, 0, 0, 0, 216000],
                 [1, "01/11/2026 20:00", "FV-1-2", "Factura de venta", "Anulado", 222222222222, "Consumidor Final", "Vendedor", 50000, 0, 0, 0, 0, 0, 50000],
                 [1, "01/11/2026 19:00", "FV-1-1", "Factura de venta", "Aprobado", 222222222222, "Consumidor Final", "Vendedor", 54000, 54000, 0, 0, 0, 0, 108000],
                 ["Total General", None, None, None, None, None, None, None, None, None, None, None, None, None, 324000]])


class SiigoPosTest(TestCase):
    def setUp(self):
        VentasExternasTest.setUp(self)

    def test_lee_por_dia_formas_de_pago_e_impoconsumo(self):
        from contabilidad.models import VentasExternas

        r = self.c.post(self.url, {"archivo": siigo_pos()}, format="multipart").data
        self.assertEqual((r["sistema"], r["punto"], r["errores"]), ("SIGP", "Caja ficticia", []))
        # sin actividad de restaurante: se registra por el total y avisa
        self.assertEqual([d["neta"] for d in r["dias"]], [Decimal("108000"), Decimal("216000")])
        self.assertTrue(any("no separa el impuesto" in a for a in r["avisos"]))
        self.assertEqual({f["nombre"]: f["total"] for f in r["formas"]}, {"Efectivo": Decimal("54000"), "Tarjetas": Decimal("270000")})
        conf = VentasExternas.objects.get(empresa=self.e, sistema="SIGP")
        self.c.patch("/api/contabilidad/ventas-externas/SIGP/", {"tarifa_incluida": "8"}, format="json")
        r = self.c.post(self.url, {"archivo": siigo_pos()}, format="multipart").data
        self.assertEqual([(d["neta"], d["impuesto"]) for d in r["dias"]],
                         [(Decimal("100000"), Decimal("8000")), (Decimal("200000"), Decimal("16000"))])
        conf.refresh_from_db()
        self.assertEqual(conf.tarifa_incluida, Decimal("8"))
