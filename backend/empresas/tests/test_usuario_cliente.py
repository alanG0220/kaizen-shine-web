"""El selector de empresas es solo para el personal de Kaizen; el usuario cliente queda fijo en su empresa."""
import io
import zipfile
from pathlib import Path

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from config import pruebas as P
from documentos.models import Documento
from empresas.models import Acceso, PerfilUsuario
from inventario.models import ProductoMaestro

XML = (Path(__file__).resolve().parents[2] / "documentos" / "tests" / "datos" / "factura_ejemplo.xml").read_bytes()


def zip_xml():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("f.xml", XML)
    b.seek(0)
    return b


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media")
class UsuarioClienteTest(TestCase):
    def setUp(self):
        self.kaizen = P.org("Kaizen", "900000001")
        self.madrid = P.empresa(self.kaizen, "901000111", "Madrid")
        self.wiki = P.empresa(self.kaizen, "901992668", "Wiki")
        P.usuario("k_aux", self.kaizen, accesos=[(self.madrid, "AUX"), (self.wiki, "AUX")])
        P.usuario("k_adm", self.kaizen, admin_org=True)
        P.usuario("madrid", cliente_de=self.madrid)
        Documento.objects.create(empresa=self.wiki, cufe="solo-wiki", tiene_xml=True)

    def test_personal_kaizen_tiene_selector_y_cliente_no(self):
        k = P.cliente("k_aux").get("/api/yo/").data
        c = P.cliente("madrid").get("/api/yo/").data
        self.assertTrue(k["selector"])
        self.assertEqual(len(k["empresas"]), 2)
        self.assertFalse(c["selector"])
        self.assertEqual([(e["razon_social"], e["rol"]) for e in c["empresas"]], [("Madrid", "Cliente")])

    def test_cliente_trabaja_en_su_empresa_sin_enviar_encabezado(self):
        r = P.cliente("madrid").post("/api/documentos/cargar/", {"zip": zip_xml()})
        self.assertEqual(r.data["nuevos"], 1)
        self.assertEqual(Documento.objects.get(cufe="cufe-ejemplo-0001").empresa, self.madrid)
        self.assertEqual(P.cliente("madrid").get("/api/documentos/").data["count"], 1)

    def test_cliente_no_puede_ver_otra_empresa_aunque_la_pida(self):
        c = P.cliente("madrid", self.wiki)
        self.assertEqual(c.get("/api/documentos/").status_code, 404)

    def test_cliente_no_activa_productos_ni_copia_ni_ve_productividad(self):
        c = P.cliente("madrid")
        prod = ProductoMaestro.objects.first()
        self.assertEqual(c.post("/api/inventario/activar/", {"productos": [prod.id]}, format="json").status_code, 403)
        self.assertEqual(c.post("/api/parametrizacion/copiar/", {"origen": self.wiki.id}, format="json").status_code, 404)
        self.assertEqual(c.get("/api/actividad/productividad/").status_code, 403)
        self.assertEqual(c.get("/api/inventario/catalogo/").status_code, 200)  # sí puede consultar

    def test_cliente_no_aparece_en_productividad_del_personal(self):
        P.cliente("madrid")
        usuarios = [f["usuario"] for f in P.cliente("k_adm").get("/api/actividad/productividad/").data["usuarios"]]
        self.assertNotIn("madrid", usuarios)

    def test_reglas_del_perfil_cliente(self):
        from django.contrib.auth.models import User

        u = User.objects.create_user("x", password=P.CLAVE)
        with self.assertRaises(ValidationError):  # cliente sin empresa
            PerfilUsuario.objects.create(usuario=u, organizacion=self.kaizen, tipo="CLI")
        cliente = User.objects.get(username="madrid")
        with self.assertRaises(ValidationError):  # al cliente no se le asignan más empresas
            Acceso.objects.create(usuario=cliente, empresa=self.wiki, rol="AUX")
        otra = P.org("Otra", "900000002")
        u2 = User.objects.create_user("y", password=P.CLAVE)
        with self.assertRaises(ValidationError):  # empresa de otra organización
            PerfilUsuario.objects.create(usuario=u2, organizacion=otra, tipo="CLI", empresa_cliente=self.madrid)
