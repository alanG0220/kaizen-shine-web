"""Eventos RADIAN reales: CUDE del anexo, XML ApplicationResponse firmado y envío (simulado) a la DIAN."""
from unittest import mock

from django.test import TestCase, override_settings
from lxml import etree
from signxml.xades import XAdESVerifier

from config import pruebas as P
from documentos.models import Documento
from facturacion_electronica.models import ConfiguracionEmisor, EventoRADIAN
from facturacion_electronica.motor import codigos as C
from facturacion_electronica.motor import emision as E
from facturacion_electronica.motor import eventos as EV
from facturacion_electronica.motor import firma as F
from facturacion_electronica.motor import soap as S
from facturacion_electronica.motor.ubl import Parte
from terceros.models import Tercero

from .test_motor import CERT_PEM, P12

NS = {"ar": EV.RAIZ, "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
      "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"}


def evento(codigo="030", **extra):
    return EV.Evento(numero="15", codigo=codigo, fecha="2026-12-05", hora="10:00:00-05:00",
                     genera=Parte(documento="901000111", dv="5", nombre="Receptora Ficticia SAS"),
                     recibe=Parte(documento="900222333", dv="1", nombre="Proveedor Ficticio SAS"),
                     factura_id="FV123", cufe="a" * 96, **extra)


class EventoXmlTest(TestCase):
    def test_cude_del_ejemplo_del_anexo(self):
        self.assertEqual(C.cude_evento("1", "2019-04-30", "19:48:50-05:00", "99998888", "800197268", "030", "FE123", "01", "11111"),
                         "0d91ba25b01f5e7dbda870a11b274501d3a62a73e91932c473c86c93f12a142a2ac45876efcde3e679024a01c0be41f9")

    def test_xml_y_firma(self):
        raiz, cude = EV.armar(evento(), "sw-id", "12345", "2")
        t = lambda xp: raiz.xpath(xp, namespaces=NS)[0].text  # noqa: E731
        self.assertEqual(t("/ar:ApplicationResponse/cbc:ProfileID"), EV.PERFIL)
        self.assertEqual(t("/ar:ApplicationResponse/cbc:UUID"), cude)
        self.assertEqual(t("//cac:DocumentResponse/cac:Response/cbc:ResponseCode"), "030")
        self.assertEqual(t("//cac:DocumentReference/cbc:UUID"), "a" * 96)
        self.assertEqual(t("//cac:SenderParty//cbc:CompanyID"), "901000111")
        self.assertEqual(t("//cac:ReceiverParty//cbc:CompanyID"), "900222333")
        xml = F.bytes_xml(F.firmar(raiz, F.cargar(P12, "clave-p12")))
        self.assertTrue(XAdESVerifier().verify(xml, x509_cert=CERT_PEM, expect_signature_policy=None))

    def test_recibo_y_reclamo(self):
        with self.assertRaisesMessage(ValueError, "quien recibe"):
            EV.armar(evento("032"), "sw", "1", "2")
        raiz, _ = EV.armar(evento("032", persona=EV.persona_desde_texto("Ana María Pérez Ruiz CC 52.123.456")), "sw", "1", "2")
        self.assertEqual(raiz.xpath("//cac:IssuerParty//cbc:ID", namespaces=NS)[0].text, "52123456")
        self.assertEqual(raiz.xpath("//cac:IssuerParty//cbc:FirstName", namespaces=NS)[0].text, "Ana María")
        with self.assertRaisesMessage(ValueError, "concepto"):
            EV.armar(evento("031"), "sw", "1", "2")
        raiz, _ = EV.armar(evento("031", concepto_reclamo="02"), "sw", "1", "2")
        rc = raiz.xpath("//cbc:ResponseCode", namespaces=NS)[0]
        self.assertEqual((rc.text, rc.get("listID")), ("031", "02"))


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media", RADIAN_ENVIADOR="facturacion_electronica.radian.EnviadorDIAN")
class EnviadorDianTest(TestCase):
    def setUp(self):
        o = P.org()
        self.e = P.empresa(o, "901000111", "Receptora")
        E.guardar_credenciales(ConfiguracionEmisor.objects.create(empresa=self.e), software_id="sw", pin="12345", p12=P12,
                               clave_p12="clave-p12")
        prov = Tercero.objects.create(nit="900222333", dv="1", nombre="Proveedor Ficticio SAS", tipo_persona="1")
        self.doc = Documento.objects.create(empresa=self.e, tercero=prov, cufe="b" * 96, prefijo="FV", numero="9",
                                            tiene_xml=True, forma_pago="2")
        P.usuario("cont", o, accesos=[(self.e, "CON")])

    def test_envia_firmado_y_guarda_cude(self):
        enviados = []

        def falso(nombre_zip, zip_bytes, cert, ambiente):
            enviados.append((nombre_zip, ambiente))
            return S.Respuesta(valido=True, codigo="00", descripcion="Procesado Correctamente")

        with mock.patch.object(S, "enviar_evento", falso):
            r = P.cliente("cont", self.e).post("/api/radian/lote/", {"documentos": [self.doc.id], "ciclo_completo": True,
                                                                     "recibido_por": "Ana Pérez 52123456"}, format="json")
        self.assertEqual((r.data["enviados"], r.data["rechazados"]), (3, 0), r.data)
        self.assertEqual(len(enviados), 3)
        self.assertTrue(enviados[0][0].startswith("z") and enviados[0][1] == "2")
        ev = EventoRADIAN.objects.get(documento=self.doc, tipo="033")
        self.assertEqual((ev.estado, len(ev.cude)), ("ENV", 96))

    def test_rechazo_de_la_dian_queda_con_el_mensaje(self):
        with mock.patch.object(S, "enviar_evento", lambda *a: S.Respuesta(valido=False, codigo="99", errores=["Regla AAH07 rechazo"])):
            r = P.cliente("cont", self.e).post("/api/radian/lote/", {"documentos": [self.doc.id], "tipos": ["030"]}, format="json")
        self.assertEqual(r.data["rechazados"], 1)
        self.assertIn("AAH07", EventoRADIAN.objects.get(documento=self.doc).mensaje)

    def test_sin_certificado(self):
        c = self.e.config_fe
        c.certificado_cifrado = ""
        c.save()
        r = P.cliente("cont", self.e).post("/api/radian/lote/", {"documentos": [self.doc.id], "tipos": ["030"]}, format="json")
        self.assertIn("certificado", r.data["omitidos"][0])
