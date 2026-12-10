"""Documento soporte en adquisiciones a no obligados: CUDS, XML firmado, emisión simulada y contabilización."""
from decimal import Decimal as D
from unittest import mock

from django.test import TestCase
from lxml import etree
from signxml.xades import XAdESVerifier

from config import pruebas as P
from contabilidad.models import Comprobante, Movimiento
from empresas import puc
from empresas.models import CuentaPUC
from facturacion_electronica.models import ConfiguracionEmisor, DocumentoElectronico, ResolucionNumeracion
from facturacion_electronica.motor import codigos as C
from facturacion_electronica.motor import emision as E
from facturacion_electronica.motor import firma as F
from facturacion_electronica.motor import soap as S
from facturacion_electronica.motor import ubl as U
from terceros.models import Tercero

from .test_motor import CERT_PEM, P12

NS = {"inv": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
      "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
      "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
      "sts": "dian:gov:co:facturaelectronica:Structures-2-1"}


def documento():
    return U.Factura(emisor=U.Parte(documento="1020304050", nombre="Vendedor Ficticio", tipo_documento="13", persona="2",
                                    tributo="ZZ"),
                     adquirente=U.Parte(documento="900111222", dv="5", nombre="Compradora Ficticia SAS"),
                     resolucion=U.Resolucion("18760000001", 1, 1000, "2026-01-01", "2027-12-31", prefijo="DS"), numero=7,
                     fecha="2026-12-05", hora="10:00:00-05:00",
                     lineas=[U.Linea("Servicio de mantenimiento", D(1), D(500000))])


class XmlSoporteTest(TestCase):
    def test_cuds_y_estructura(self):
        raiz, cuds = U.documento_soporte(documento(), "sw", "12345", "2")
        esperado = C.sha384("DS72026-12-0510:00:00-05:00500000.00010.00500000.00102030405090011122212345" + "2")
        self.assertEqual(cuds, esperado)
        t = lambda xp: raiz.xpath(xp, namespaces=NS)[0].text  # noqa: E731
        self.assertEqual(t("/inv:Invoice/cbc:InvoiceTypeCode"), "05")
        self.assertEqual(t("/inv:Invoice/cbc:CustomizationID"), "10")
        self.assertEqual(raiz.xpath("/inv:Invoice/cbc:UUID", namespaces=NS)[0].get("schemeName"), "CUDS-SHA384")
        self.assertEqual(t("//sts:SoftwareProvider/sts:ProviderID"), "900111222")  # la empresa que compra
        self.assertEqual(t("//cac:AccountingSupplierParty//cac:PartyTaxScheme/cbc:CompanyID"), "1020304050")
        self.assertEqual(t("//cac:InvoiceLine/cac:InvoicePeriod/cbc:DescriptionCode"), "1")
        self.assertIn("NumSNO: 1020304050", t("//sts:QRCode"))
        xml = F.bytes_xml(F.firmar(raiz, F.cargar(P12, "clave-p12")))
        self.assertTrue(XAdESVerifier().verify(xml, x509_cert=CERT_PEM, expect_signature_policy=None))


class EmisionSoporteTest(TestCase):
    def setUp(self):
        o = P.org()
        self.e = P.empresa(o, "900111222", "Compradora Ficticia SAS", programa="KAI")
        self.e.dv = "5"
        self.e.save()
        puc.aplicar(self.e)
        c = E.guardar_credenciales(ConfiguracionEmisor.objects.create(empresa=self.e), software_id="sw", pin="12345", p12=P12,
                                   clave_p12="clave-p12")
        c.ambiente = "1"
        c.save()
        ResolucionNumeracion.objects.create(emisor=c, tipo_documento="05", numero_resolucion="18760000001", fecha_resolucion="2026-01-01",
                                            prefijo="DS", desde=1, hasta=1000, vigencia_desde="2026-01-01", vigencia_hasta="2030-12-31")
        self.vendedor = Tercero.objects.create(nit="1020304050", nombre="Vendedor Ficticio", tipo_persona="2")
        P.usuario("conta", o, accesos=[(self.e, "CON")])
        self.c = P.cliente("conta", self.e)

    def test_emite_y_contabiliza_al_aceptar(self):
        sug = self.c.get("/api/fe/documentos-soporte/").data["sugeridas"]
        self.assertTrue(all(sug.values()), sug)
        datos = {"tercero": self.vendedor.id, "lineas": [{"descripcion": "Mantenimiento", "cantidad": 1, "precio": "500000"}],
                 "gasto": sug["gasto"]["id"], "por_pagar": sug["por_pagar"]["id"], "retefuente": "20000",
                 "cuenta_retefuente": sug["cuenta_retefuente"]["id"]}
        with mock.patch.object(S, "enviar_documento", return_value=S.Respuesta(valido=True, codigo="00", clave="x")):
            r = self.c.post("/api/fe/documentos-soporte/", datos, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        doc = DocumentoElectronico.objects.get(pk=r.data["id"])
        self.assertEqual((doc.tipo, doc.prefijo, doc.estado, doc.nombre_archivo[:2]), ("05", "DS", "ACE", "ds"))
        comp = Comprobante.objects.get(empresa=self.e, origen=f"fe.documento:{doc.id}")
        movs = {m.cuenta.codigo: (m.debito, m.credito) for m in Movimiento.objects.filter(comprobante=comp).select_related("cuenta")}
        self.assertEqual(movs[CuentaPUC.objects.get(pk=sug["gasto"]["id"]).codigo], (D("500000.00"), 0))
        self.assertEqual(movs[CuentaPUC.objects.get(pk=sug["cuenta_retefuente"]["id"]).codigo], (0, D("20000.00")))
        self.assertEqual(movs[CuentaPUC.objects.get(pk=sug["por_pagar"]["id"]).codigo], (0, D("480000.00")))

    def test_validaciones(self):
        r = self.c.post("/api/fe/documentos-soporte/", {"tercero": self.vendedor.id, "retefuente": "10",
                                                        "lineas": [{"precio": "100"}]}, format="json")
        self.assertIn("cuenta de la retención", r.data["error"])
        ResolucionNumeracion.objects.all().update(activa=False)
        r = self.c.post("/api/fe/documentos-soporte/", {"tercero": self.vendedor.id, "lineas": [{"precio": "100"}]}, format="json")
        self.assertIn("resolución de documento soporte", r.data["error"])
