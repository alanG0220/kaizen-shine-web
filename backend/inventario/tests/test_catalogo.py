from django.test import TestCase, override_settings

from config import pruebas as P
from empresas.parametrizacion import copiar
from inventario.models import GrupoInventario, ProductoEmpresa, ProductoMaestro, UnidadMedida


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media")
class CatalogoTest(TestCase):
    def setUp(self):
        self.kaizen = P.org("Kaizen", "900000001")
        self.otra = P.org("Otra", "900000002")
        self.wiki = P.empresa(self.kaizen, "901992668", "Wiki")
        self.madrid = P.empresa(self.kaizen, "901000111", "Madrid")
        self.ajena = P.empresa(self.otra, "800", "Ajena")
        P.usuario("cont", self.kaizen, accesos=[(self.wiki, "CON")])
        P.usuario("aux", self.kaizen, accesos=[(self.wiki, "AUX")])
        P.usuario("adm", self.kaizen, admin_org=True)
        P.usuario("o_adm", self.otra, admin_org=True)
        self.fruv = GrupoInventario.objects.get(organizacion=None, codigo="FRU")
        self.cebolla = ProductoMaestro.objects.get(nombre="Cebolla cabezona blanca")

    def catalogo(self, usuario, empresa, **q):
        return P.cliente(usuario, empresa).get("/api/inventario/catalogo/", q).data

    def test_catalogo_inicial_cargado(self):
        self.assertGreaterEqual(ProductoMaestro.objects.filter(organizacion=None).count(), 60)
        self.assertFalse(GrupoInventario.objects.get(codigo="ASE").es_materia_prima)
        self.assertEqual(self.cebolla.grupo, self.fruv)

    def test_buscar_por_sinonimo_de_factura(self):
        nombres = [p["nombre"] for p in self.catalogo("cont", self.wiki, buscar="CEB. CABEZONA")["productos"]]
        self.assertEqual(nombres, ["Cebolla cabezona blanca"])

    def test_activar_grupo_completo_y_ver_marcados(self):
        r = P.cliente("cont", self.wiki).post("/api/inventario/activar/", {"grupos": [self.fruv.id]}, format="json")
        self.assertEqual(r.status_code, 200)
        n = self.fruv.productos.count()
        self.assertEqual(r.data["activados_nuevos"], n)
        activos = self.catalogo("cont", self.wiki, solo_activos="1")["productos"]
        self.assertEqual(len(activos), n)
        # En otra empresa no aparece activo
        self.assertEqual(len(self.catalogo("adm", self.madrid, solo_activos="1")["productos"]), 0)

    def test_mismo_producto_no_se_duplica_entre_empresas(self):
        for e in (self.wiki, self.madrid):
            P.cliente("adm", e).post("/api/inventario/activar/", {"productos": [self.cebolla.id]}, format="json")
        self.assertEqual(ProductoMaestro.objects.filter(nombre="Cebolla cabezona blanca").count(), 1)
        self.assertEqual(ProductoEmpresa.objects.filter(producto=self.cebolla).count(), 2)

    def test_desactivar_conserva_codigo(self):
        c = P.cliente("cont", self.wiki)
        c.post("/api/inventario/activar/", {"productos": [self.cebolla.id]}, format="json")
        ProductoEmpresa.objects.filter(empresa=self.wiki).update(codigo_programa="0101")
        c.post("/api/inventario/activar/", {"productos": [self.cebolla.id], "activo": False}, format="json")
        pe = ProductoEmpresa.objects.get(empresa=self.wiki, producto=self.cebolla)
        self.assertEqual((pe.activo, pe.codigo_programa), (False, "0101"))

    def test_auxiliar_no_activa(self):
        r = P.cliente("aux", self.wiki).post("/api/inventario/activar/", {"productos": [self.cebolla.id]}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_producto_propio_de_una_organizacion_no_lo_ve_otra(self):
        propio = ProductoMaestro.objects.create(
            organizacion=self.kaizen, codigo="K001", nombre="Salsa de la casa Wiki",
            grupo=GrupoInventario.objects.get(codigo="ABA"), unidad=UnidadMedida.objects.get(codigo="KGM"),
        )
        self.assertIn("K001", [p["codigo"] for p in self.catalogo("adm", self.madrid, buscar="casa")["productos"]])
        self.assertEqual(self.catalogo("o_adm", self.ajena, buscar="casa")["productos"], [])
        P.cliente("o_adm", self.ajena).post("/api/inventario/activar/", {"productos": [propio.id]}, format="json")
        self.assertFalse(ProductoEmpresa.objects.filter(empresa=self.ajena).exists())

    def test_copiar_productos_activos_a_otra_empresa(self):
        P.cliente("cont", self.wiki).post("/api/inventario/activar/", {"grupos": [self.fruv.id]}, format="json")
        r = copiar(self.wiki, self.madrid, ["productos"])
        self.assertEqual(r.creados["productos"], self.fruv.productos.count())
