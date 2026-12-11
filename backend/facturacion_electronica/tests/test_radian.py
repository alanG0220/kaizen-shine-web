from django.test import TestCase, override_settings

from config import pruebas as P
from documentos.models import Documento
from facturacion_electronica.models import ConfiguracionEmisor, EventoRADIAN


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media", RADIAN_ENVIADOR="facturacion_electronica.radian.EnviadorFalso")
class RadianTest(TestCase):
    def setUp(self):
        o = P.org()
        self.e = P.empresa(o, "901000111", "Madrid")
        ConfiguracionEmisor.objects.create(empresa=self.e)
        P.usuario("cont", o, accesos=[(self.e, "CON")])
        P.usuario("aux", o, accesos=[(self.e, "AUX")])
        mk = lambda cufe, fp: Documento.objects.create(empresa=self.e, cufe=cufe, numero=cufe, tiene_xml=True, forma_pago=fp)
        self.credito1, self.credito2, self.contado = mk("c1", "2"), mk("c2", "2"), mk("c3", "1")

    def lote(self, usuario="cont", **datos):
        return P.cliente(usuario, self.e).post("/api/radian/lote/", datos, format="json")

    def test_ciclo_completo_en_lote(self):
        r = self.lote(documentos=[self.credito1.id, self.credito2.id, self.contado.id], ciclo_completo=True,
                      recibido_por="Laura Gómez CC 123")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["enviados"], 6)  # 3 eventos x 2 facturas a crédito
        self.assertTrue(any("no es a crédito" in o for o in r.data["omitidos"]))
        tipos = list(EventoRADIAN.objects.filter(documento=self.credito1).values_list("tipo", flat=True))
        self.assertEqual(sorted(tipos), ["030", "032", "033"])
        self.assertEqual(EventoRADIAN.objects.get(documento=self.credito1, tipo="032").recibido_por, "Laura Gómez CC 123")

    def test_orden_obligatorio_y_sin_repetir(self):
        r = self.lote(documentos=[self.credito1.id], tipos=["033"])
        self.assertIn("primero debe enviarse", r.data["omitidos"][0])
        self.lote(documentos=[self.credito1.id], tipos=["030"])
        r = self.lote(documentos=[self.credito1.id], tipos=["030", "032"], recibido_por="Laura Gómez 123")
        self.assertEqual(r.data["enviados"], 1)
        self.assertIn("ya enviado", r.data["omitidos"][0])

    def test_reclamo_excluye_aceptacion_y_exige_motivo(self):
        self.assertEqual(self.lote(documentos=[self.credito1.id], tipos=["030", "031"]).status_code, 400)
        r = self.lote(documentos=[self.credito1.id], tipos=["030", "031"], motivo_reclamo="02")
        self.assertTrue(any("Recibo del bien" in o for o in r.data["omitidos"]))  # el reclamo va después del 032
        self.lote(documentos=[self.credito1.id], tipos=["032", "031"], motivo_reclamo="02", recibido_por="Ana Pérez 52123456")
        r = self.lote(documentos=[self.credito1.id], tipos=["032", "033"], recibido_por="Ana Pérez 52123456")
        self.assertTrue(any("ya tiene reclamo" in o for o in r.data["omitidos"]))

    def test_recibo_exige_quien_recibe(self):
        self.assertIn("documento", self.lote(documentos=[self.credito1.id], ciclo_completo=True).data["error"])

    def test_auxiliar_no_envia(self):
        self.assertEqual(self.lote("aux", documentos=[self.credito1.id], ciclo_completo=True, recibido_por="Ana 1").status_code, 403)

    @override_settings(RADIAN_ENVIADOR="facturacion_electronica.radian.EnviadorPendiente")
    def test_sin_software_configurado_queda_rechazado_y_se_puede_reintentar(self):
        r = self.lote(documentos=[self.credito1.id], tipos=["030"])
        self.assertEqual(r.data["rechazados"], 1)
        with self.settings(RADIAN_ENVIADOR="facturacion_electronica.radian.EnviadorFalso"):
            self.assertEqual(self.lote(documentos=[self.credito1.id], tipos=["030"]).data["enviados"], 1)

    def test_empresa_sin_configuracion_de_facturacion(self):
        ConfiguracionEmisor.objects.all().delete()
        self.assertEqual(self.lote(documentos=[self.credito1.id], ciclo_completo=True, recibido_por="Ana 1").status_code, 400)

    def test_sin_xml_se_envia_con_aviso_en_recibo_y_aceptacion(self):
        lst = Documento.objects.create(empresa=self.e, cufe="lst1", numero="L1", tiene_xml=False, forma_pago="2")
        r = self.lote(documentos=[lst.id], ciclo_completo=True, recibido_por="Laura Gómez CC 123")
        self.assertEqual(r.data["enviados"], 3)
        self.assertEqual(len(r.data["avisos"]), 2)  # 032 y 033, no el acuse
        self.assertIn("sin XML", r.data["avisos"][0])

