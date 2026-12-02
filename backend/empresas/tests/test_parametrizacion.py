"""Copiar parametrización entre empresas sin mezclar sus datos."""
from decimal import Decimal

from django.test import TestCase, override_settings

from config import pruebas as P
from documentos.models import Documento
from empresas.models import CuentaPUC, FormaPago, Impuesto, Sede, Bodega, TipoComprobante
from terceros.models import ReglaTercero, Tercero


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media")
class ParametrizacionTest(TestCase):
    def setUp(self):
        self.kaizen = P.org("Kaizen", "900000001")
        self.otra = P.org("Otra", "900000002")
        self.wiki = P.empresa(self.kaizen, "901992668", "Wiki")
        self.madrid = P.empresa(self.kaizen, "901000111", "Madrid")
        self.ajena = P.empresa(self.otra, "800", "Ajena")
        P.usuario("adm", self.kaizen, admin_org=True)
        P.usuario("aux", self.kaizen, accesos=[(self.madrid, "AUX"), (self.wiki, "AUX")])
        P.usuario("o_adm", self.otra, admin_org=True)
        # Parametrización de Wiki
        c_costo = CuentaPUC.objects.create(empresa=self.wiki, codigo="61350501", nombre="Costo alimentos")
        c_rete = CuentaPUC.objects.create(empresa=self.wiki, codigo="23654001", nombre="Retención compras")
        CuentaPUC.objects.create(empresa=self.wiki, codigo="22050501", nombre="Proveedores")
        TipoComprobante.objects.create(empresa=self.wiki, clase="FC", codigo_programa="1", nombre="Factura compra",
                                       id_externo="5636", centro_costo_obligatorio=True)
        Impuesto.objects.create(empresa=self.wiki, tipo="RTF", nombre="Compras 2,5%", porcentaje=Decimal("2.5"),
                                cuenta=c_rete, id_externo="999")
        FormaPago.objects.create(empresa=self.wiki, nombre="Crédito proveedores", cuenta=c_rete)
        s = Sede.objects.create(empresa=self.wiki, nombre="Centro Mayor", centro_costo="99004")
        Bodega.objects.create(sede=s, nombre="Principal", codigo_programa="9900401")
        t = Tercero.objects.create(nit="900123456", nombre="Carnes SAS")
        ReglaTercero.objects.create(empresa=self.wiki, tercero=t, cuenta=c_costo, estado="APRO")
        Documento.objects.create(empresa=self.wiki, cufe="solo-de-wiki", tiene_xml=True)

    def copiar(self, usuario, destino, **datos):
        return P.cliente(usuario, destino).post("/api/parametrizacion/copiar/", {"origen": self.wiki.id, **datos}, format="json")

    def test_copia_todo_sin_movimientos(self):
        r = self.copiar("adm", self.madrid)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["creados"]["puc"], 3)
        self.assertEqual(CuentaPUC.objects.filter(empresa=self.madrid).count(), 3)
        self.assertEqual(Sede.objects.get(empresa=self.madrid).bodegas.count(), 1)
        imp = Impuesto.objects.get(empresa=self.madrid)
        self.assertEqual(imp.cuenta.empresa, self.madrid)          # la cuenta es la del destino, no la del origen
        self.assertEqual(imp.id_externo, "")                       # el ID de SIIGO no se copia
        self.assertEqual(TipoComprobante.objects.get(empresa=self.madrid).id_externo, "")
        regla = ReglaTercero.objects.get(empresa=self.madrid)
        self.assertEqual(regla.estado, "PROP")                     # llega como propuesta para aprobar
        self.assertFalse(Documento.objects.filter(empresa=self.madrid).exists())  # nunca copia documentos

    def test_copia_parcial_y_sin_duplicar(self):
        self.copiar("adm", self.madrid, partes=["puc"])
        self.assertFalse(Impuesto.objects.filter(empresa=self.madrid).exists())
        r = self.copiar("adm", self.madrid, partes=["puc"])
        self.assertEqual(r.data["creados"], {})
        self.assertEqual(r.data["omitidos"]["puc"], 3)

    def test_auxiliar_no_puede_copiar(self):
        self.assertEqual(self.copiar("aux", self.madrid).status_code, 403)

    def test_otra_organizacion_no_puede_copiar_de_kaizen(self):
        self.assertEqual(self.copiar("o_adm", self.ajena).status_code, 404)

    def test_plantilla_publica_disponible_para_otras_organizaciones(self):
        self.wiki.es_plantilla = True
        self.wiki.plantilla_publica = True
        self.wiki.save()
        r = self.copiar("o_adm", self.ajena, partes=["puc", "comprobantes"])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(CuentaPUC.objects.filter(empresa=self.ajena).count(), 3)
        origenes = P.cliente("o_adm", self.ajena).get("/api/parametrizacion/origenes/").data["origenes"]
        self.assertEqual([o["razon_social"] for o in origenes], ["Wiki"])

    def test_plantilla_no_recibe_documentos(self):
        self.wiki.es_plantilla = True
        self.wiki.save()
        import io
        r = P.cliente("adm", self.wiki).post("/api/documentos/cargar/", {"zip": io.BytesIO(b"x")})
        self.assertEqual(r.status_code, 400)
