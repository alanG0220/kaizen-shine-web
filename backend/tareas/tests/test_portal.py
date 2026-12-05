"""Portal del cliente: ve solo lo suyo, sube soportes privados y no ve notas internas (datos ficticios)."""
import shutil
import tempfile
from datetime import date, timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from config import pruebas as P
from tareas.models import EntregaCliente, FichaCliente, Integrante, InformeMensual, SeguimientoCliente, SoporteCliente

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class PortalTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.org = P.org("Firma Portal")
        self.e = P.empresa(self.org, "900121212", "Panaderia Ficticia SAS")
        self.otra = P.empresa(self.org, "900343434", "Otra Ficticia SAS")
        ana = Integrante.objects.create(organizacion=self.org, nombre="Ana Analista", correo="ana@firma.test")
        FichaCliente.objects.create(empresa=self.e, analista=ana, manual={"documentos": [{"documento": "Extractos", "frecuencia": "Mensual"}]})
        P.usuario("cliente-pan", cliente_de=self.e)
        P.usuario("cliente-otra", cliente_de=self.otra)
        P.usuario("jefe-portal", self.org, admin_org=True)
        self.cli = P.cliente("cliente-pan")
        self.otro = P.cliente("cliente-otra")
        self.firma = P.cliente("jefe-portal", self.e)
        SeguimientoCliente.objects.create(empresa=self.e, texto="NOTA INTERNA: cliente demorado con pagos", compromiso="Enviar extractos",
                                          fecha_compromiso=timezone.localdate() + timedelta(days=3))
        InformeMensual.objects.create(empresa=self.e, periodo=date(2026, 10, 1), estado="EMI",
                                      datos={"cliente": "Panaderia Ficticia SAS", "nit": "900121212", "periodo": "2026-10", "mes": "octubre de 2026",
                                             "contable": None, "impuestos": {"vencieron": [], "proximas": [], "pagado": "0"}})
        InformeMensual.objects.create(empresa=self.e, periodo=date(2026, 11, 1), estado="BOR", datos={})

    def test_resumen_solo_lo_suyo(self):
        d = self.cli.get("/api/portal/").data
        self.assertEqual(d["cliente"], "Panaderia Ficticia SAS")
        self.assertEqual(d["analista"]["nombre"], "Ana Analista")
        self.assertEqual([x["documento"] for x in d["entregas"]][:1], ["Extractos"])
        self.assertEqual(d["compromisos"][0]["compromiso"], "Enviar extractos")
        self.assertNotIn("NOTA INTERNA", str(d))
        self.assertEqual([i["periodo"] for i in d["informes"]], ["2026-10"])  # el borrador no se ve
        self.assertEqual(self.cli.get("/api/portal/informes/2026-11/").status_code, 404)
        self.assertIn("Octubre de 2026", self.cli.get("/api/portal/informes/2026-10/").data["html"])
        # El personal de la firma no entra al portal y el cliente no entra al control de tareas
        self.assertEqual(self.firma.get("/api/portal/").status_code, 403)
        self.assertEqual(self.cli.get(f"/api/tareas/clientes/{self.e.id}/").status_code, 403)

    def test_subir_y_descargar_soportes(self):
        self.cli.get("/api/portal/")  # crea las ventanas de entrega del manual
        entrega = EntregaCliente.objects.filter(empresa=self.e).first()
        r = self.cli.post("/api/portal/soportes/", {"archivo": [SimpleUploadedFile("extracto.pdf", b"%PDF-1.4 ficticio")], "entrega": entrega.id},
                          format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        sid = r.data[0]["id"]
        self.assertTrue(SeguimientoCliente.objects.filter(empresa=self.e, tipo="ENT").exists())
        self.assertEqual(self.cli.post("/api/portal/soportes/", {"archivo": [SimpleUploadedFile("virus.exe", b"MZ")]}, format="multipart").status_code, 400)
        # Descarga: el cliente y la firma sí; otro cliente no
        r = self.cli.get(f"/api/portal/soportes/{sid}/archivo/")
        self.assertEqual((r.status_code, b"".join(r.streaming_content)), (200, b"%PDF-1.4 ficticio"))
        self.assertEqual(self.firma.get(f"/api/portal/soportes/{sid}/archivo/").status_code, 200)
        self.assertEqual(self.otro.get(f"/api/portal/soportes/{sid}/archivo/").status_code, 404)
        # La firma lo revisa y marca la entrega como recibida
        self.assertEqual(len(self.firma.get(f"/api/tareas/clientes/{self.e.id}/soportes/").data), 1)
        self.firma.patch(f"/api/tareas/soportes/{sid}/", {"revisado": True, "marcar_recibido": True}, format="json")
        self.assertTrue(EntregaCliente.objects.get(pk=entrega.id).recibido)
        self.assertEqual(self.otro.get("/api/portal/").data["soportes"], [])
        self.assertTrue(SoporteCliente.objects.get(pk=sid).archivo.name.startswith(f"soportes/{self.e.id}/"))

    @mock.patch("config.correo.enviar_correo", return_value=True)
    def test_mensaje_al_analista(self, enviar):
        self.assertEqual(self.cli.post("/api/portal/mensajes/", {"texto": "¿Ya salió el certificado?"}, format="json").status_code, 201)
        self.assertEqual(enviar.call_args.args[0], "ana@firma.test")
        self.assertTrue(SeguimientoCliente.objects.filter(empresa=self.e, tipo="NOV", texto__contains="certificado").exists())
