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
        self.assertEqual((r.data["listados"], r.data["descargados"], r.data["nuevos"]), (2, 1, 2))
        self.assertEqual(r.data["pendientes_sin_xml"], 1)
        doc = Documento.objects.get(cufe="cufe-ejemplo-0001")
        self.assertTrue(doc.tiene_xml and doc.en_listado_dian)
        self.assertEqual(doc.lineas.count(), 2)
        sin = Documento.objects.get(cufe="cufe-sin-xml")
        self.assertEqual((sin.estado, sin.subtotal, sin.iva, sin.forma_pago), ("IMP", 50000, 9500, "2"))

    @override_settings(DIAN_CLIENTE="documentos.dian.falso.ClienteDIANSoloListado")
    def test_solo_listado_como_el_portal(self):
        r = self.sincronizar()
        self.assertEqual((r.data["estado"], r.data["listados"], r.data["descargados"], r.data["errores"]), ("OK", 2, 0, ""))
        self.assertEqual(Documento.objects.filter(empresa=self.madrid, tiene_xml=False, estado="IMP").count(), 2)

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


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media", DIAN_SINCRONO=True, DIAN_PAUSA_SEG=0)
class PortalDIANTest(TestCase):
    """El cliente real contra respuestas simuladas del portal (sin internet)."""

    ENLACE = "https://catalogo-vpfe.dian.gov.co/User/AuthToken?pk=10910094|1023923499&rk=901000111&token=abc-secreto-123"

    def test_enlace_valido_y_errores_sin_token(self):
        from documentos.dian.cliente import TokenInvalido, leer_enlace

        self.assertEqual(leer_enlace(self.ENLACE)[1:], ("901000111", "abc-secreto-123"))
        for malo in ("abc-secreto-123", "https://otro-sitio.co/User/AuthToken?rk=1&token=abc-secreto-123",
                     "http://catalogo-vpfe.dian.gov.co/User/AuthToken?rk=1&token=abc-secreto-123"):
            with self.assertRaises(TokenInvalido) as e:
                leer_enlace(malo)
            self.assertNotIn("abc-secreto-123", str(e.exception))

    def test_exporta_y_lee_el_listado(self):
        from datetime import date
        from unittest import mock

        from documentos.dian.cliente import ClienteDIANPortal
        from documentos.tests.test_lector import listado_completo

        excel = listado_completo(["Factura electrónica", "cufe-p", "7", "FE", "Crédito", "01-12-2026", "900555444",
                                  "PROVEEDOR FICTICIO SAS", "901000111", 1900, 0, 0, 0, 0, 11900, "Aprobado", "Recibido"])
        pagina = ('<form action="/Document/Export" method="post"><input name="__RequestVerificationToken" value="x1">'
                  '<input name="Type" value="0"><input name="AmountAdmin" value="150000"><input name="GroupCode" value="0">'
                  '</form><table id="tableExport"><tbody>{}</tbody></table>')
        fila = ('<tr><td>10-12-2026</td><td>u</td><td>Desde 01-12-2026 Hasta 10-12-2026</td><td>Recibidos</td>'
                '<td>Excel</td><td>1</td><td></td><td><a href="/Document/DescargarArchivo?pk=1&rk=2">d</a></td></tr>')
        respuestas = []

        def pedir(metodo, url, **kw):
            r = mock.Mock(status_code=200, history=[], headers={"content-type": "text/html"})
            r.url = url if "AuthToken" not in url else "https://catalogo-vpfe.dian.gov.co/"
            respuestas.append((metodo, url.split("?")[0], kw.get("data")))
            if "DescargarArchivo" in url:
                r.headers = {"content-type": "application/octet-stream"}
                r.content, r.text = excel, ""
            else:
                n_get_export = sum(1 for m, u, _ in respuestas if m == "GET" and u.endswith("/Document/Export"))
                r.text = pagina.format(fila if n_get_export >= 3 else "")  # el archivo aparece en la 2.ª consulta
            return r

        c = ClienteDIANPortal(self.ENLACE, "901000111")
        c.ESPERA_SEG = 0
        with mock.patch("requests.Session.request", side_effect=pedir):
            docs = c.listar_recibidos(date(2026, 12, 1), date(2026, 12, 10))
        self.assertEqual([d.cufe for d in docs], ["cufe-p"])
        self.assertEqual(docs[0].como_fila()["forma_pago"], "Crédito")
        post = next(d for m, u, d in respuestas if m == "POST")
        self.assertEqual((post["GroupCode"], post["StartDate"], post["EndDate"], post["__RequestVerificationToken"]),
                         ("2", "12/1/2026 12:00:00 AM", "12/10/2026 11:59:59 PM", "x1"))
        self.assertFalse(any("Received" in u or "DownloadZipFiles" in u for _, u, _ in respuestas))  # no toca lo protegido

    def test_token_de_otra_empresa_y_desafio(self):
        from datetime import date
        from unittest import mock

        from documentos.dian.cliente import ClienteDIANPortal, ErrorDIAN, VerificacionHumana

        with self.assertRaises(ErrorDIAN) as e:
            ClienteDIANPortal(self.ENLACE, "901992668").listar_recibidos(date(2026, 12, 1), date(2026, 12, 2))
        self.assertIn("901000111", str(e.exception))
        r = mock.Mock(status_code=403, history=[], headers={"content-type": "text/html"}, text="cf-chl-")
        r.url = "https://catalogo-vpfe.dian.gov.co/User/AuthToken"
        with mock.patch("requests.Session.request", return_value=r), self.assertRaises(VerificacionHumana):
            ClienteDIANPortal(self.ENLACE, "901000111").listar_recibidos(date(2026, 12, 1), date(2026, 12, 2))


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media", DIAN_CLIENTE="documentos.dian.falso.ClienteDIANSoloListado",
                   DIAN_SINCRONO=True, DIAN_PAUSA_SEG=0, DIAN_CERTIFICADO_PAUSA_SEG=0)
class CertificadoDIANTest(TestCase):
    """XML con el certificado de la empresa (servicio web oficial, GetXmlByDocumentKey): sin portal ni captcha."""

    def setUp(self):
        o = P.org()
        self.madrid = P.empresa(o, "901000111", "Madrid")
        P.usuario("aux", o, accesos=[(self.madrid, "AUX")])
        self.c = P.cliente("aux", self.madrid)

    def test_sin_certificado_lo_dice(self):
        r = self.c.get("/api/dian/traer-xml/")
        self.assertFalse(r.data["certificado"])
        self.assertIn("certificado de firma", r.data["mensaje"])
        r = self.c.post("/api/dian/traer-xml/", {"desde": "2026-11-01", "hasta": "2026-11-30"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_listado_y_luego_xml_por_certificado(self):
        from pathlib import Path
        from unittest import mock

        xml = (Path(__file__).parent / "datos" / "factura_ejemplo.xml").read_bytes()
        self.c.post("/api/dian/sincronizar/", {"token": TOKEN_VALIDO, "desde": "2026-11-01", "hasta": "2026-11-30"}, format="json")
        self.assertEqual(Documento.objects.filter(empresa=self.madrid, tiene_xml=False).count(), 2)

        def descargar(cufe, cert, ambiente="1"):
            from facturacion_electronica.motor.soap import ErrorDIAN

            if cufe == "cufe-ejemplo-0001":
                return xml
            raise ErrorDIAN("La DIAN no entregó el XML (404 No encontrado)")

        with mock.patch("documentos.dian.certificado.certificado_de", return_value=object()), \
                mock.patch("facturacion_electronica.motor.soap.descargar_xml", side_effect=descargar):
            r = self.c.post("/api/dian/traer-xml/", {"desde": "2026-11-01", "hasta": "2026-11-30"}, format="json")
        self.assertEqual((r.status_code, r.data["estado"], r.data["origen"]), (202, "OK", "CER"))
        self.assertEqual((r.data["listados"], r.data["descargados"], r.data["pendientes_sin_xml"]), (2, 1, 1))
        self.assertIn("404", r.data["errores"])
        doc = Documento.objects.get(cufe="cufe-ejemplo-0001")
        self.assertTrue(doc.tiene_xml)
        self.assertEqual(doc.lineas.count(), 2)

    def test_sobre_firmado_de_la_consulta(self):
        """El sobre de GetXmlByDocumentKey lleva el método, el CUFE y la firma WS-Security como el resto de servicios."""
        from facturacion_electronica.motor import soap
        from facturacion_electronica.motor import firma as F
        from facturacion_electronica.tests.test_motor import P12

        cuerpo = soap.sobre("GetXmlByDocumentKey", [("trackId", "abc123")], F.cargar(P12, "clave-p12"), "1").decode()
        self.assertIn("GetXmlByDocumentKey", cuerpo)
        self.assertIn("<wcf:trackId>abc123</wcf:trackId>", cuerpo)
        self.assertIn("SignatureValue", cuerpo)


class TercerosDesdeXmlTest(TestCase):
    """El XML completa la ficha del proveedor y actualiza sus responsabilidades (retenciones bien practicadas)."""

    def test_completa_contacto_y_actualiza_responsabilidades(self):
        from pathlib import Path

        from documentos.importador import Resultado, guardar_factura
        from terceros.models import Tercero

        e = P.empresa(P.org(), "901000111", "Madrid")
        Tercero.objects.create(nit="900123456", nombre="DISTRIBUIDORA DE CARNES EJEMPLO SAS", responsabilidades="O-23")
        r = Resultado()
        guardar_factura(e, "x.xml", (Path(__file__).parent / "datos" / "factura_ejemplo.xml").read_bytes(), r)
        t = Tercero.objects.get(nit="900123456")
        self.assertEqual((t.responsabilidades, t.direccion, t.correo, t.telefono),
                         ("O-13;O-23", "CALLE 1 # 2-3 BODEGA 4", "facturas@carnes-ejemplo.co", "6015550000"))
        self.assertTrue(any("cambiaron de «O-23» a «O-13;O-23»" in a for a in r.avisos), r.avisos)
