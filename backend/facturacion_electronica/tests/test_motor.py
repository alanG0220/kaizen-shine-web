"""Pruebas del motor de factura electrónica (sin conexión a la DIAN: el envío se simula)."""
import base64
import datetime
import io
import zipfile
from decimal import Decimal as D
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from lxml import etree
from signxml.xades import XAdESVerifier

from config import pruebas as P
from facturacion_electronica.models import ConfiguracionEmisor, DocumentoElectronico
from facturacion_electronica.motor import codigos as C
from facturacion_electronica.motor import emision as E
from facturacion_electronica.motor import firma as F
from facturacion_electronica.motor import soap as S
from facturacion_electronica.motor import ubl as U

CLAVE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
NOMBRE = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Empresa Prueba SAS")])
CERT = (x509.CertificateBuilder().subject_name(NOMBRE).issuer_name(NOMBRE).public_key(CLAVE.public_key()).serial_number(7)
        .not_valid_before(datetime.datetime(2026, 1, 1)).not_valid_after(datetime.datetime(2035, 1, 1)).sign(CLAVE, hashes.SHA256()))
P12 = pkcs12.serialize_key_and_certificates(b"prueba", CLAVE, CERT, None, serialization.BestAvailableEncryption(b"clave-p12"))
CERT_PEM = CERT.public_bytes(serialization.Encoding.PEM).decode()


class CodigosTest(TestCase):
    def test_cufe_del_ejemplo_oficial_del_anexo(self):
        # Anexo técnico 1.9, numeral 11.2: el resultado debe ser idéntico al de la DIAN
        cufe = C.cufe("323200000129", "2019-01-16", "10:53:10-05:00", "1500000.00", "285000.00", "0.00", "0.00",
                      "1785000.00", "700085371", "800199436", "693ff6f2a553c3646a063436fd4dd9ded0311471", "1")
        self.assertEqual(cufe, "8bb918b19ba22a694f1da11c643b5e9de39adf60311cf179179e9b33381030bcd4c3c3f156c506ed5908f9276f5bd9b4")

    def test_qr_y_codigo_de_seguridad(self):
        self.assertEqual(len(C.codigo_seguridad_software("id", "12345", "SETP990000001")), 96)
        qr = C.texto_qr("SETP1", "2026-12-04", "12:00:00-05:00", "900111222", "222222222222", 100, 19, 0, 119, "abc", "2")
        self.assertIn("ValTolFac: 119.00", qr)
        self.assertTrue(qr.endswith("catalogo-vpfe-hab.dian.gov.co/document/searchqr?documentkey=abc"))


def factura_prueba():
    return U.Factura(
        emisor=U.Parte("900111222", "Empresa Prueba SAS", dv="5", responsabilidades="O-13"),
        adquirente=U.Parte("222222222222", "Consumidor final", tipo_documento="13", persona="2", tributo="ZZ"),
        resolucion=U.Resolucion("18760000001", 990000000, 995000000, "2019-01-19", "2030-01-19", "SETP", "clave-tecnica"),
        numero=990000001, fecha="2026-12-04", hora="12:00:00-05:00",
        lineas=[U.Linea("Almuerzo", D(2), D(25000), iva=D(19)), U.Linea("Postre", D(1), D(8000), inc=D(8), iva=D(0))])


class XmlYFirmaTest(TestCase):
    def test_xml_totales_y_firma_valida(self):
        raiz, cufe = U.factura(factura_prueba(), "software-id", "12345", "2")
        ns = {k or "inv": v for k, v in U.NS.items()}
        t = lambda xp: raiz.xpath(xp, namespaces=ns)[0].text  # noqa: E731
        self.assertEqual(t("/inv:Invoice/cbc:ID"), "SETP990000001")
        self.assertEqual(t("//cac:LegalMonetaryTotal/cbc:LineExtensionAmount"), "58000.00")
        self.assertEqual(t("//cac:LegalMonetaryTotal/cbc:PayableAmount"), "68140.00")  # 58000 + IVA 9500 + INC 640
        self.assertEqual(raiz.xpath("/inv:Invoice/cbc:UUID", namespaces=ns)[0].text, cufe)
        firmado = F.firmar(raiz, F.cargar(P12, "clave-p12"))
        xml = F.bytes_xml(firmado)
        self.assertEqual(xml.count(b"<ds:Signature "), 1)
        self.assertIn(b"politicadefirmav2.pdf", xml)
        self.assertIn(b"<xades:ClaimedRole>supplier</xades:ClaimedRole>", xml)
        # La firma queda en el segundo UBLExtension y verifica con el certificado
        ext = etree.fromstring(xml).xpath("//ext:UBLExtension[2]//ds:Signature", namespaces=ns)
        self.assertEqual(len(ext), 1)
        self.assertTrue(XAdESVerifier().verify(xml, x509_cert=CERT_PEM, expect_signature_policy=None))

    def test_certificado_errado(self):
        with self.assertRaisesMessage(F.ErrorCertificado, "No se pudo abrir"):
            F.cargar(P12, "otra")


class SoapTest(TestCase):
    def test_sobre_firmado_ws_security(self):
        cert = F.cargar(P12, "clave-p12")
        env = etree.fromstring(S.sobre("GetStatusZip", [("trackId", "abc")], cert, "2"))
        q = lambda xp: env.xpath(xp, namespaces={"wsa": S.WSA, "ds": S.DS, "wcf": S.WCF})  # noqa: E731
        to = q("//wsa:To")[0]
        self.assertEqual(to.text, S.URL["2"])
        self.assertEqual(q("//wcf:GetStatusZip/wcf:trackId")[0].text, "abc")
        digest = base64.b64encode(__import__("hashlib").sha256(
            etree.tostring(to, method="c14n", exclusive=True, inclusive_ns_prefixes=["soap", "wcf"])).digest()).decode()
        self.assertEqual(q("//ds:DigestValue")[0].text, digest)
        info = etree.tostring(q("//ds:SignedInfo")[0], method="c14n", exclusive=True, inclusive_ns_prefixes=["wsa", "soap", "wcf"])
        CERT.public_key().verify(base64.b64decode(q("//ds:SignatureValue")[0].text), info, padding.PKCS1v15(), hashes.SHA256())

    def test_interpreta_respuestas(self):
        ok = b"""<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body><SendBillSyncResponse xmlns="http://wcf.dian.colombia">
        <SendBillSyncResult><b:ErrorMessage xmlns:b="x"><c:string xmlns:c="y">Regla: FAJ43b, Notificaci\xc3\xb3n</c:string></b:ErrorMessage>
        <b:IsValid xmlns:b="x">true</b:IsValid><b:StatusCode xmlns:b="x">00</b:StatusCode><b:StatusDescription xmlns:b="x">Procesado Correctamente.</b:StatusDescription>
        <b:XmlDocumentKey xmlns:b="x">cufe123</b:XmlDocumentKey></SendBillSyncResult></SendBillSyncResponse></s:Body></s:Envelope>"""
        r = S.interpretar(ok)
        self.assertEqual((r.valido, r.codigo, r.clave, len(r.errores)), (True, "00", "cufe123", 1))
        with self.assertRaisesMessage(S.ErrorDIAN, "rechazó"):
            S.interpretar(b'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body><s:Fault><s:Reason>'
                          b'<s:Text>InvalidSecurity</s:Text></s:Reason></s:Fault></s:Body></s:Envelope>')


class EmisionTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", "Empresa Prueba SAS")
        self.e.dv = "5"
        self.e.save()
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        self.conta = P.cliente("conta", self.e)

    def test_credenciales_cifradas_y_set_de_pruebas(self):
        r = self.conta.get("/api/fe/").data
        self.assertIn("certificado de firma digital", r["faltantes"])
        r = self.conta.post("/api/fe/credenciales/", {"software_id": "sw-1", "pin": "12345", "test_set_id": "ts-1",
                                                      "clave": "clave-p12", "archivo": SimpleUploadedFile("c.p12", P12)})
        self.assertEqual((r.status_code, r.data["faltantes"], r.data["tiene_pin"]), (200, [], True))
        self.assertNotIn("12345", str(r.data))
        c = ConfiguracionEmisor.objects.get(empresa=self.e)
        self.assertNotIn("12345", c.pin_cifrado)
        self.assertEqual(E.pin(c), "12345")
        enviados = []

        def falso(nombre_zip, contenido, test_set_id, cert):
            enviados.append((nombre_zip, test_set_id, zipfile.ZipFile(io.BytesIO(contenido)).namelist()))
            return S.Respuesta(clave=f"track-{len(enviados)}")
        with mock.patch.object(S, "enviar_set_pruebas", side_effect=falso):
            r = self.conta.post("/api/fe/set-pruebas/", {"cantidad": 3}, format="json")
        self.assertEqual(r.data["enviados"], 3)
        docs = DocumentoElectronico.objects.order_by("numero")
        self.assertEqual([d.numero for d in docs], [990000000, 990000001, 990000002])
        self.assertEqual({d.estado for d in docs}, {"ENV"})
        self.assertTrue(enviados[0][0].startswith("z0900111222000"))
        self.assertTrue(enviados[0][2][0].startswith("fv0900111222000") and enviados[0][1] == "ts-1")
        self.assertTrue(XAdESVerifier().verify(docs[0].xml_firmado.encode(), x509_cert=CERT_PEM, expect_signature_policy=None))
        with mock.patch.object(S, "estado_zip", return_value=S.Respuesta(valido=True, codigo="00", descripcion="Procesado")):
            r = self.conta.post(f"/api/fe/documentos/{docs[0].id}/consultar/")
        self.assertEqual(r.data["estado"], "ACE")

    def test_sin_conexion_queda_para_reenviar(self):
        E.guardar_credenciales(ConfiguracionEmisor.objects.create(empresa=self.e), software_id="sw", pin="1", p12=P12,
                               clave_p12="clave-p12", test_set_id="ts")
        with mock.patch.object(S, "enviar_set_pruebas", side_effect=S.ErrorDIAN("No hubo conexión con la DIAN")):
            d = E.set_de_pruebas(self.e, 1)[0]
        self.assertEqual(d.estado, "ERR")
        with mock.patch.object(S, "enviar_set_pruebas", return_value=S.Respuesta(clave="t")):
            r = self.conta.post(f"/api/fe/documentos/{d.id}/reenviar/")
        self.assertEqual((r.data["estado"], r.data["numero"]), ("ENV", "SETP990000000"))  # mismo número

    def test_permisos_y_aislamiento(self):
        P.usuario("aux", self.org, accesos=[(self.e, "AUX")])
        r = P.cliente("aux", self.e).post("/api/fe/credenciales/", {"software_id": "x"})
        self.assertEqual(r.status_code, 403)
        otra = P.empresa(self.org, "900333444")
        cfg = ConfiguracionEmisor.objects.create(empresa=otra)
        d = DocumentoElectronico.objects.create(empresa=otra, tipo="01", ambiente="2", numero=1, fecha="2026-12-04T12:00:00Z",
                                                adquirente_documento="1", adquirente_nombre="x", total=1, cufe="c",
                                                nombre_archivo="fv", xml_firmado="<x/>")
        self.assertEqual(self.conta.get(f"/api/fe/documentos/{d.id}/xml/").status_code, 404)
        self.assertTrue(cfg)


def nota_prueba(clase="NC", concepto="2", lineas=None):
    f = factura_prueba()
    return U.Nota(emisor=f.emisor, adquirente=f.adquirente, resolucion=U.Resolucion("", 0, 0, "", ""), numero=1,
                  fecha="2026-12-05", hora="09:00:00-05:00", lineas=lineas or f.lineas, clase=clase, concepto=concepto,
                  prefijo_nota=clase, referencia=U.Referencia("SETP990000001", "cufe-factura", "2026-12-04"))


class NotasXmlTest(TestCase):
    def test_nota_credito(self):
        n = nota_prueba()
        raiz, cude = U.nota(n, "software-id", "12345", "2")
        ns = {"cbc": U.NS["cbc"], "cac": U.NS["cac"], "sts": U.NS["sts"]}
        self.assertEqual(raiz.tag, "{urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2}CreditNote")
        self.assertEqual((raiz.findtext("cbc:CustomizationID", namespaces=ns), raiz.findtext("cbc:CreditNoteTypeCode", namespaces=ns),
                          raiz.findtext("cbc:ID", namespaces=ns)), ("20", "91", "NC1"))
        t = n.totales()
        esperado = C.cude("NC1", "2026-12-05", "09:00:00-05:00", t["base"], t["iva"], t["inc"], 0, t["total"], "900111222",
                          "222222222222", "12345", "2")
        uuid = raiz.find("cbc:UUID", ns)
        self.assertEqual((cude, uuid.text, uuid.get("schemeName")), (esperado, esperado, "CUDE-SHA384"))
        ref = raiz.find("cac:BillingReference/cac:InvoiceDocumentReference", ns)
        self.assertEqual((ref.findtext("cbc:ID", namespaces=ns), ref.findtext("cbc:UUID", namespaces=ns)), ("SETP990000001", "cufe-factura"))
        self.assertEqual(raiz.findtext("cac:DiscrepancyResponse/cbc:ResponseCode", namespaces=ns), "2")
        self.assertIsNone(raiz.find(".//sts:InvoiceControl", ns))  # la nota no lleva resolución
        self.assertEqual(len(raiz.findall("cac:CreditNoteLine", ns)), 2)
        self.assertEqual(raiz.findtext("cac:LegalMonetaryTotal/cbc:PayableAmount", namespaces=ns), C.dos(t["total"]))
        firmado = F.bytes_xml(F.firmar(raiz, F.cargar(P12, "clave-p12")))
        self.assertTrue(XAdESVerifier().verify(firmado, x509_cert=CERT_PEM, expect_signature_policy=None))

    def test_nota_debito(self):
        raiz, _ = U.nota(nota_prueba("ND", "1", [U.Linea("Intereses", D(1), D(2000))]), "software-id", "12345", "2")
        ns = {"cbc": U.NS["cbc"], "cac": U.NS["cac"]}
        self.assertEqual(etree.QName(raiz).localname, "DebitNote")
        self.assertEqual(raiz.findtext("cbc:CustomizationID", namespaces=ns), "30")
        self.assertIsNotNone(raiz.find("cac:RequestedMonetaryTotal", ns))
        self.assertIsNotNone(raiz.find("cac:DebitNoteLine/cbc:DebitedQuantity", ns))
        with self.assertRaises(ValueError):
            U.nota(nota_prueba("ND", "9"), "s", "1", "2")

    def test_lee_la_factura_emitida(self):
        raiz, _ = U.factura(factura_prueba(), "software-id", "12345", "2")
        xml = etree.tostring(raiz)
        a = U.leer_adquirente(xml)
        self.assertEqual((a.documento, a.tipo_documento, a.tributo, a.persona), ("222222222222", "13", "ZZ", "2"))
        lineas = U.leer_lineas(xml)
        self.assertEqual([(l.descripcion, l.cantidad, l.precio, l.iva, l.inc) for l in lineas],
                         [("Almuerzo", D("2.00"), D("25000.00"), D("19.00"), D("0")), ("Postre", D("1.00"), D("8000.00"), D("0.00"), D("8.00"))])


class NotasEmisionTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", "Empresa Prueba SAS")
        self.e.dv = "5"
        self.e.save()
        E.guardar_credenciales(ConfiguracionEmisor.objects.create(empresa=self.e), software_id="sw", pin="12345", p12=P12,
                               clave_p12="clave-p12", test_set_id="ts")
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        self.conta = P.cliente("conta", self.e)

    def test_set_con_notas_y_limites(self):
        with mock.patch.object(S, "enviar_set_pruebas", side_effect=lambda *a: S.Respuesta(clave="t")) as envio:
            r = self.conta.post("/api/fe/set-pruebas/", {"cantidad": 2, "notas": 1}, format="json")
        self.assertEqual((r.status_code, r.data["enviados"], envio.call_count), (200, 4, 4))
        nc = DocumentoElectronico.objects.get(tipo="91")
        nd = DocumentoElectronico.objects.get(tipo="92")
        factura = nc.referencia
        self.assertEqual((nc.total, nc.numero, nc.prefijo, nc.concepto), (factura.total, 1, "NC", "2"))
        self.assertTrue(nc.nombre_archivo.startswith("nc0900111222000") and nd.nombre_archivo.startswith("nd0900111222000"))
        self.assertEqual(nd.referencia, factura)
        # Una segunda anulación superaría el total de la factura
        with mock.patch.object(S, "enviar_set_pruebas", return_value=S.Respuesta(clave="t")):
            r = self.conta.post(f"/api/fe/documentos/{factura.id}/nota/", {"clase": "NC", "concepto": "2"}, format="json")
            self.assertIn("superarían", r.data["error"])
            r = self.conta.post(f"/api/fe/documentos/{factura.id}/nota/", {"clase": "ND", "concepto": "3"}, format="json")
            self.assertIn("líneas", r.data["error"])
            r = self.conta.post(f"/api/fe/documentos/{factura.id}/nota/", {"clase": "ND", "concepto": "3", "lineas": [
                {"descripcion": "Ajuste", "cantidad": 1, "precio": "1500", "iva": 19}]}, format="json")
        self.assertEqual((r.status_code, r.data["numero"], r.data["referencia"], r.data["total"]), (201, "ND2", factura.prefijo + str(factura.numero), D("1785.00")))
        r = self.conta.post(f"/api/fe/documentos/{nc.id}/nota/", {"clase": "NC", "concepto": "2"}, format="json")
        self.assertIn("Solo se hacen notas sobre facturas", r.data["error"])

    def test_en_produccion_exige_factura_aceptada(self):
        d = DocumentoElectronico.objects.create(empresa=self.e, tipo="01", ambiente="1", numero=5, prefijo="FE",
                                                fecha="2026-12-04T12:00:00Z", adquirente_documento="1", adquirente_nombre="x",
                                                total=100, cufe="c", nombre_archivo="fv", xml_firmado="<x/>", estado="ENV")
        r = self.conta.post(f"/api/fe/documentos/{d.id}/nota/", {"clase": "NC", "concepto": "2"}, format="json")
        self.assertIn("aceptada", r.data["error"])


class LlaveYCertificadoTest(TestCase):
    """La entidad entrega el certificado (.cer) para la llave que se generó con la CSR: Kaizen arma el .p12."""

    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", "Empresa Prueba SAS")
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        self.conta = P.cliente("conta", self.e)
        self.llave_pem = CLAVE.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption())

    def test_arma_p12_con_cer_der_o_pem(self):
        p12, clave = F.armar_p12(self.llave_pem, CERT.public_bytes(serialization.Encoding.DER))
        self.assertEqual(F.cargar(p12, clave).titular.split(",")[0].replace("CN=", ""), "Empresa Prueba SAS")
        p12, clave = F.armar_p12(self.llave_pem, CERT_PEM.encode())
        self.assertTrue(F.cargar(p12, clave))

    def test_llave_que_no_corresponde(self):
        otra = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        with self.assertRaisesMessage(F.ErrorCertificado, "no corresponde"):
            F.armar_p12(otra, CERT_PEM.encode())
        with self.assertRaises(F.ErrorCertificado):
            F.armar_p12(b"no es una llave", CERT_PEM.encode())

    def test_api(self):
        r = self.conta.post("/api/fe/credenciales/", {"llave": SimpleUploadedFile("Private-key.key.txt", self.llave_pem),
                                                      "certificado": SimpleUploadedFile("cert.cer", CERT.public_bytes(serialization.Encoding.DER)),
                                                      "software_id": "sw", "pin": "12345"})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertIn("Empresa Prueba SAS", r.data["certificado"]["titular"])
        self.assertNotIn("PRIVATE", str(r.data))
        c = ConfiguracionEmisor.objects.get(empresa=self.e)
        self.assertTrue(E.certificado(c))  # se puede abrir con la clave cifrada que guardó Kaizen
        r = self.conta.post("/api/fe/credenciales/", {"llave": SimpleUploadedFile("k.key", self.llave_pem)})
        self.assertIn("juntos", r.data["error"])
