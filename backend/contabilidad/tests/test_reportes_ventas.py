"""Reportes de ventas (POS, facturación electrónica y libros). Datos ficticios."""
from datetime import date
from decimal import Decimal as D
from io import BytesIO

from django.test import TestCase
from django.utils import timezone
from openpyxl import load_workbook

from config import pruebas as P
from contabilidad import reportes_ventas as RV
from contabilidad import servicios as S
from empresas.models import CuentaPUC
from inventario.tests import test_informes_restaurante as TIR
from inventario.tests import test_produccion as TP
from terceros.models import Tercero

XML = """<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
 xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
 xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">
 <cbc:UUID>cufe-ficticio</cbc:UUID><cbc:ID>FE7</cbc:ID><cbc:IssueDate>{fecha}</cbc:IssueDate>
 <cac:AccountingSupplierParty><cac:Party><cac:PartyTaxScheme><cbc:RegistrationName>Empresa</cbc:RegistrationName>
  <cbc:CompanyID schemeID="1">900111222</cbc:CompanyID></cac:PartyTaxScheme></cac:Party></cac:AccountingSupplierParty>
 <cac:PaymentMeans><cbc:ID>2</cbc:ID></cac:PaymentMeans>
 <cac:LegalMonetaryTotal><cbc:LineExtensionAmount>300000</cbc:LineExtensionAmount><cbc:PayableAmount>357000</cbc:PayableAmount></cac:LegalMonetaryTotal>
 <cac:InvoiceLine><cbc:InvoicedQuantity>3</cbc:InvoicedQuantity><cbc:LineExtensionAmount>300000</cbc:LineExtensionAmount>
  <cac:TaxTotal><cac:TaxSubtotal><cbc:TaxAmount>57000</cbc:TaxAmount><cac:TaxCategory><cbc:Percent>19</cbc:Percent>
  <cac:TaxScheme><cbc:ID>01</cbc:ID></cac:TaxScheme></cac:TaxCategory></cac:TaxSubtotal></cac:TaxTotal>
  <cac:Item><cbc:Description>Asesoría ficticia</cbc:Description></cac:Item></cac:InvoiceLine>
</Invoice>"""


class ReportesVentasTest(TestCase):
    producir_salsa_y_lasana = TP.ProduccionTest.producir_salsa_y_lasana

    def setUp(self):
        TP.ProduccionTest.setUp(self)
        TIR.InformesRestauranteTest.vender(self)  # 2 cuentas del POS de 2 lasañas (21.600 con INC 8 %) a consumidor final
        from django.contrib.auth.models import User

        from facturacion_electronica.models import DocumentoElectronico

        self.hoy = timezone.localdate()
        vendedora = User.objects.create_user("vendedora", first_name="Ana", last_name="Ficticia")
        DocumentoElectronico.objects.create(
            empresa=self.emp, tipo="01", ambiente="1", prefijo="FE", numero=7, fecha=timezone.now(),
            adquirente_documento="900555444", adquirente_nombre="Cliente Ficticio SAS", total=D("357000"), cufe="cufe-ficticio",
            nombre_archivo="fv.xml", xml_firmado=XML.format(fecha=self.hoy), estado="ACE", origen=f"fe.manual:{vendedora.id}")
        DocumentoElectronico.objects.create(  # el set de pruebas no cuenta
            empresa=self.emp, tipo="01", ambiente="2", prefijo="SETP", numero=1, fecha=timezone.now(), adquirente_documento="1",
            adquirente_nombre="Prueba", total=D("1"), cufe="x", nombre_archivo="p.xml", xml_firmado=XML.format(fecha=self.hoy),
            set_pruebas=True, origen="set-pruebas")

    def test_reportes(self):
        h = self.hoy
        c = RV.generar(self.emp, "cliente", h, h)
        self.assertEqual([(f["cliente"], f["base"], f["documentos"]) for f in c["filas"]],
                         [("Cliente Ficticio SAS", D("300000"), 1), ("Consumidor final", D("80000.00"), 2)])
        self.assertEqual(c["totales"]["total"], D("357000") + D("86400.00"))
        p = RV.generar(self.emp, "producto", h, h)
        lasana = next(f for f in p["filas"] if f["producto"] == "Lasaña")
        self.assertEqual((lasana["cantidad"], lasana["precio_promedio"]), (D("4"), D("20000.00")))
        v = RV.generar(self.emp, "vendedor_producto", h, h)
        self.assertIn(("Ana Ficticia", "Asesoría ficticia"), [(f["vendedor"], f["producto"]) for f in v["filas"]])
        m = RV.generar(self.emp, "mes_cliente", h.replace(day=1), h)
        self.assertEqual(m["totales"]["total"], D("380000.00"))
        fp = RV.generar(self.emp, "forma_pago", h, h)
        self.assertEqual({f["forma_pago"] for f in fp["filas"]}, {"Efectivo", "Crédito"})
        docs = RV.generar(self.emp, "documentos", h, h)
        self.assertEqual(len(docs["filas"]), 3)
        with self.assertRaises(RV.ErrorReporte):
            RV.generar(self.emp, "cliente", h, date(h.year - 3, 1, 1))

    def test_contable_y_api(self):
        org = self.emp.organizacion
        cli = CuentaPUC.objects.create(empresa=self.emp, codigo="13050599", nombre="Clientes")
        ing = CuentaPUC.objects.create(empresa=self.emp, codigo="41350599", nombre="Ventas")
        t = Tercero.objects.create(nit="800123123", nombre="Comprador Ficticio")
        L = S.Linea
        S.contabilizar(self.emp, self.hoy, "MAN", [L(cuenta=cli, debito=D(500), tercero=t), L(cuenta=ing, credito=D(500), tercero=t)], "Venta")
        d = RV.generar(self.emp, "contable", self.hoy, self.hoy)
        fila = next(f for f in d["filas"] if f["nit"] == "800123123")
        self.assertEqual(fila["total"], D(500))
        P.usuario("conta", org, accesos=[(self.emp, "CON")])
        cl = P.cliente("conta", self.emp)
        r = cl.get("/api/contabilidad/reportes-ventas/", {"reporte": "cliente", "desde": str(self.hoy), "hasta": str(self.hoy)})
        self.assertEqual(r.status_code, 200)
        r = cl.get("/api/contabilidad/reportes-ventas/", {"reporte": "mes_producto", "desde": str(self.hoy), "hasta": str(self.hoy),
                                                           "formato": "xlsx"})
        self.assertEqual(r.status_code, 200)
        ws = load_workbook(BytesIO(r.content)).active
        self.assertEqual(ws["A1"].value, self.emp.razon_social)
        self.assertEqual(ws["A4"].value, "Producto")
        self.assertEqual(cl.get("/api/contabilidad/reportes-ventas/", {"reporte": "nada"}).status_code, 400)
