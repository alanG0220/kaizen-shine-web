from django.contrib.auth.models import User
from django.test import TestCase

from config import pruebas as P
from empresas.models import CuentaPUC
from inventario.models import GrupoInventario
from inventario.servicios import activar
from terceros.aprendizaje import aprender, reconocer_producto, sugerir
from terceros.models import ReglaItem, ReglaTercero, Tercero


class AprendizajeTest(TestCase):
    def setUp(self):
        o = P.org()
        self.wiki = P.empresa(o, "901992668", "Wiki")
        self.madrid = P.empresa(o, "901000111", "Madrid")
        self.u = P.usuario("cont", o, accesos=[(self.wiki, "CON")])
        self.c_mp = CuentaPUC.objects.create(empresa=self.wiki, codigo="1405", nombre="Materias primas")
        self.c_gasto = CuentaPUC.objects.create(empresa=self.wiki, codigo="5195", nombre="Diversos")
        self.carnes = Tercero.objects.create(nit="900123456", nombre="Carnes SAS")
        self.nuevo = Tercero.objects.create(nit="800111222", nombre="Fruver Nuevo SAS")
        activar(self.wiki, grupos=[GrupoInventario.objects.get(codigo="FRUV").id])

    def test_reconoce_producto_por_sinonimo_de_factura(self):
        self.assertEqual(reconocer_producto(self.wiki, "CEB. CABEZONA BLANCA X KG").nombre, "Cebolla cabezona blanca")
        self.assertEqual(reconocer_producto(self.wiki, "Cebolla larga junca").nombre, "Cebolla larga")
        self.assertIsNone(reconocer_producto(self.madrid, "CEBOLLA CABEZONA"))  # en Madrid no está activa

    def test_sin_historial_no_sugiere(self):
        s = sugerir(self.wiki, self.carnes, ["PULPA DE RES"])
        self.assertEqual((s.origen, s.cuenta_id), ("ninguna", None))

    def test_tres_aprobaciones_seguidas_vuelven_automatica_la_regla(self):
        for i in range(2):
            aprender(self.wiki, self.carnes, self.c_mp, self.u)
            s = sugerir(self.wiki, self.carnes)
            self.assertEqual(s.origen, "regla")
            self.assertFalse(s.automatica)
        aprender(self.wiki, self.carnes, self.c_mp, self.u)
        s = sugerir(self.wiki, self.carnes)
        self.assertEqual((s.origen, s.cuenta_id, s.automatica), ("regla_automatica", self.c_mp.id, True))
        self.assertFalse(s.aprobar_directo)  # por defecto: listo para aprobar en lote
        self.assertEqual(ReglaTercero.objects.get().estado, "APRO")
        self.wiki.aprobacion_automatica = True
        self.wiki.save()
        self.assertTrue(sugerir(self.wiki, self.carnes).aprobar_directo)

    def test_una_correccion_cambia_la_cuenta_y_reinicia(self):
        for _ in range(3):
            aprender(self.wiki, self.carnes, self.c_mp, self.u)
        aprender(self.wiki, self.carnes, self.c_gasto, self.u, corregida=True)
        r = ReglaTercero.objects.get()
        self.assertEqual((r.cuenta, r.automatica, r.aprobaciones_seguidas, r.veces_corregida), (self.c_gasto, False, 0, 1))
        s = sugerir(self.wiki, self.carnes)
        self.assertEqual((s.cuenta_id, s.origen), (self.c_gasto.id, "regla"))

    def test_umbral_configurable_y_bloqueo(self):
        self.wiki.aprendizaje_aprobaciones = 1
        self.wiki.save()
        aprender(self.wiki, self.carnes, self.c_mp, self.u)
        self.assertTrue(ReglaTercero.objects.get().automatica)
        otro = Tercero.objects.create(nit="1", nombre="Bloqueado")
        ReglaTercero.objects.create(empresa=self.wiki, tercero=otro, cuenta=self.c_mp, bloquear_automatica=True)
        aprender(self.wiki, otro, self.c_mp, self.u)
        self.assertFalse(ReglaTercero.objects.get(tercero=otro).automatica)

    def test_proveedor_nuevo_con_productos_conocidos_usa_el_aprendizaje_por_item(self):
        aprender(self.wiki, self.carnes, self.c_mp, self.u, descripciones=["TOMATE CHONTO X KG"])
        self.assertTrue(ReglaItem.objects.filter(producto__nombre="Tomate chonto", cuenta=self.c_mp).exists())
        s = sugerir(self.wiki, self.nuevo, ["TOMATE CHONTO MADURO", "BOLSA"])
        self.assertEqual((s.origen, s.cuenta_id), ("item", self.c_mp.id))
        self.assertEqual(s.por_linea[0]["producto"], "Tomate chonto")
        self.assertIsNone(s.por_linea[1]["producto"])

    def test_lo_aprendido_en_una_empresa_no_pasa_a_otra(self):
        for _ in range(3):
            aprender(self.wiki, self.carnes, self.c_mp, self.u)
        self.assertEqual(sugerir(self.madrid, self.carnes).origen, "ninguna")
