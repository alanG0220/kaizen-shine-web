"""Aislamiento SaaS: ninguna organización ni empresa ve datos de otra."""
import io
import zipfile
from pathlib import Path

from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings

from config import pruebas as P
from documentos.models import Documento
from empresas.models import Acceso
from terceros.models import Tercero

XML = (Path(__file__).resolve().parents[2] / "documentos" / "tests" / "datos" / "factura_ejemplo.xml").read_bytes()


def zip_xml():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("f.xml", XML)
    b.seek(0)
    return b


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media")
class MultitenantTest(TestCase):
    def setUp(self):
        self.kaizen = P.org("Kaizen", "900000001")
        self.otra = P.org("Otra Firma", "900000002")
        # El mismo cliente (mismo NIT) atendido por las dos firmas: copias aisladas
        self.k_madrid = P.empresa(self.kaizen, "901000111", "Madrid (Kaizen)")
        self.k_wiki = P.empresa(self.kaizen, "901992668", "Wiki (Kaizen)")
        self.o_madrid = P.empresa(self.otra, "901000111", "Madrid (Otra)")
        P.usuario("k_aux", self.kaizen, accesos=[(self.k_madrid, "AUX")])
        P.usuario("k_admin", self.kaizen, admin_org=True)
        P.usuario("o_admin", self.otra, admin_org=True)
        P.usuario("plataforma", plataforma=True)

    def test_mismo_cufe_en_dos_organizaciones_queda_separado(self):
        for u, e in (("k_admin", self.k_madrid), ("o_admin", self.o_madrid)):
            r = P.cliente(u, e).post("/api/documentos/cargar/", {"zip": zip_xml()})
            self.assertEqual(r.data["nuevos"], 1)
        self.assertEqual(Documento.objects.filter(cufe="cufe-ejemplo-0001").count(), 2)

    def test_admin_de_organizacion_solo_ve_su_organizacion(self):
        nombres = lambda u: sorted(e["razon_social"] for e in P.cliente(u).get("/api/yo/").data["empresas"])
        self.assertEqual(nombres("k_admin"), ["Madrid (Kaizen)", "Wiki (Kaizen)"])
        self.assertEqual(nombres("o_admin"), ["Madrid (Otra)"])
        self.assertEqual(len(nombres("plataforma")), 3)

    def test_no_puede_seleccionar_empresa_de_otra_organizacion(self):
        c = P.cliente("o_admin", self.k_madrid)
        self.assertEqual(c.get("/api/documentos/").status_code, 404)
        self.assertEqual(c.post("/api/documentos/cargar/", {"zip": zip_xml()}).status_code, 404)

    def test_documentos_solo_de_la_empresa_activa(self):
        P.cliente("k_admin", self.k_madrid).post("/api/documentos/cargar/", {"zip": zip_xml()})
        self.assertEqual(P.cliente("k_admin", self.k_madrid).get("/api/documentos/").data["count"], 1)
        self.assertEqual(P.cliente("k_admin", self.k_wiki).get("/api/documentos/").data["count"], 0)

    def test_terceros_solo_los_relacionados_con_la_empresa_activa(self):
        P.cliente("k_admin", self.k_madrid).post("/api/documentos/cargar/", {"zip": zip_xml()})
        Tercero.objects.create(nit="1", nombre="Proveedor de otro cliente")
        nits = lambda e: [t["nit"] for t in P.cliente("k_admin", e).get("/api/terceros/").data["results"]]
        self.assertEqual(nits(self.k_madrid), ["900123456"])
        self.assertEqual(nits(self.k_wiki), [])

    def test_acceso_no_cruza_organizaciones(self):
        u = P.usuario("o_aux", self.otra)
        with self.assertRaises(ValidationError):
            Acceso.objects.create(usuario=u, empresa=self.k_madrid, rol="AUX")

    def test_organizacion_suspendida_no_ve_nada(self):
        self.otra.activa = False
        self.otra.save()
        self.assertEqual(P.cliente("o_admin").get("/api/yo/").data["empresas"], [])

    def test_limite_de_empresas_del_plan(self):
        self.otra.max_empresas = 1
        self.otra.save()
        from empresas.models import Empresa

        nueva = Empresa(organizacion=self.otra, nit="123", razon_social="Excede plan", programa_contable="WO")
        with self.assertRaises(ValidationError):
            nueva.full_clean()

    @override_settings(STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    })
    def test_panel_admin_solo_para_plataforma(self):
        from django.contrib.auth.models import User

        User.objects.filter(username="k_admin").update(is_staff=True)  # aunque tenga is_staff
        c = Client()
        c.login(username="k_admin", password=P.CLAVE)
        self.assertNotEqual(c.get("/admin/").status_code, 200)
        c.login(username="plataforma", password=P.CLAVE)
        self.assertEqual(c.get("/admin/").status_code, 200)

    def test_rechaza_xml_de_otro_receptor(self):
        r = P.cliente("k_admin", self.k_wiki).post("/api/documentos/cargar/", {"zip": zip_xml()})
        self.assertEqual(r.data["nuevos"], 0)
        self.assertIn("no se cargó", r.data["errores"][0])
        self.assertFalse(Documento.objects.exists())
