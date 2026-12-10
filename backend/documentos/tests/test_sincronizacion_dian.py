import logging

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from config import pruebas as P
from documentos.dian.falso import TOKEN_VALIDO
from documentos.models import Documento, SincronizacionDIAN


@override_settings(
    MEDIA_ROOT="/tmp/kaizen-test-media",
    DIAN_CLIENTE="documentos.dian.falso.ClienteDIANFalso",
    DIAN_SINCRONO=True,
    DIAN_PAUSA_SEG=0,
)
class SincronizacionDIANTest(TestCase):
    def setUp(self):
        o = P.org()
        self.madrid = P.empresa(o, "901000111", "Madrid")
        self.wiki = P.empresa(o, "901992668", "Wiki")
        P.usuario("aux", o, accesos=[(self.madrid, "AUX"), (self.wiki, "AUX")])

    def sincronizar(self, token=TOKEN_VALIDO, empresa=None, **fechas):
        datos = {"token": token, "desde": "2026-11-01", "hasta": "2026-11-30", **fechas}
        return P.cliente("aux", empresa or self.madrid).post("/api/dian/sincronizar/", datos, format="json")

    def test_trae_listado_y_xml(self):
        r = self.sincronizar()
        self.assertEqual(r.status_code, 202)
        self.assertEqual(r.data["estado"], "OK")
        self.assertEqual((r.data["listados"], r.data["descargados"], r.data["nuevos"]), (2, 1, 1))
        self.assertEqual(r.data["pendientes_sin_xml"], 1)
        doc = Documento.objects.get(cufe="cufe-ejemplo-0001")
        self.assertTrue(doc.tiene_xml and doc.en_listado_dian)
        self.assertEqual(doc.lineas.count(), 2)
        self.assertEqual(Documento.objects.get(cufe="cufe-sin-xml").motivo_pendiente, "Falta XML")

    def test_segunda_vez_no_duplica_ni_vuelve_a_descargar(self):
        self.sincronizar()
        r = self.sincronizar()
        self.assertEqual((r.data["nuevos"], r.data["descargados"]), (0, 0))
        self.assertEqual(Documento.objects.filter(empresa=self.madrid).count(), 2)

    def test_el_token_nunca_se_guarda(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger("prueba").info("inicio")
            self.sincronizar(token="token-secreto-invalido")
        s = SincronizacionDIAN.objects.get()
        guardado = " ".join(str(getattr(s, f.name)) for f in s._meta.fields)
        self.assertNotIn("token-secreto-invalido", guardado)
        self.assertNotIn("token-secreto-invalido", "\n".join(logs.output))
        self.assertEqual(s.estado, "ERR")
        self.assertIn("token", s.mensaje.lower())

    def test_el_token_no_aparece_en_errores_de_validacion(self):
        r = self.sincronizar(token="token-secreto-xyz", desde="2026-12-01", hasta="2026-11-01")
        self.assertEqual(r.status_code, 400)
        self.assertNotIn("token-secreto-xyz", str(r.data))

    def test_documentos_de_otro_receptor_no_entran(self):
        # El listado falso es del NIT de Madrid; sincronizando en Wiki se rechaza todo
        r = self.sincronizar(empresa=self.wiki)
        self.assertEqual(r.data["nuevos"], 0)
        self.assertFalse(Documento.objects.filter(empresa=self.wiki).exists())
        self.assertIn("otro receptor", r.data["errores"])

    def test_rango_maximo_y_una_a_la_vez(self):
        self.assertEqual(self.sincronizar(desde="2026-01-01", hasta="2026-11-30").status_code, 400)
        SincronizacionDIAN.objects.create(empresa=self.madrid, usuario=User.objects.first(), desde="2026-11-01",
                                          hasta="2026-11-30", estado="EJE")
        self.assertEqual(self.sincronizar().status_code, 409)

    def test_listar_avance(self):
        self.sincronizar()
        r = P.cliente("aux", self.madrid).get("/api/dian/sincronizar/")
        self.assertEqual(len(r.data), 1)
        self.assertNotIn("token", r.data[0])
