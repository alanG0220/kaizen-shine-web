"""Informes de gestión del restaurante con datos ficticios: food cost teórico y real, menú, compras, rotación y tiempos."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.utils import timezone

from config import pruebas as P
from empresas.models import FormaPago, Sede
from inventario.produccion import entrada, salida, terminar
from inventario.tests.test_produccion import ProduccionTest


class InformesRestauranteTest(ProduccionTest):
    def vender(self):
        from facturacion_electronica.models import ConfiguracionEmisor, ResolucionNumeracion
        from pos.models import CategoriaCarta, ItemCarta, PuntoVenta
        from pos.servicios import abrir_turno, agregar, cerrar, nueva_venta

        terminar(self.producir_salsa_y_lasana())
        sede = Sede.objects.create(empresa=self.emp, nombre="Centro", centro_costo="01")
        hoy = timezone.localdate()
        res = ResolucionNumeracion.objects.create(
            emisor=ConfiguracionEmisor.objects.create(empresa=self.emp), tipo_documento="20", numero_resolucion="1",
            fecha_resolucion=hoy, prefijo="P", desde=1, hasta=100, vigencia_desde=hoy, vigencia_hasta=hoy + timedelta(days=365))
        self.punto = PuntoVenta.objects.create(empresa=self.emp, sede=sede, nombre="Caja", resolucion=res, es_restaurante=False)
        cat = CategoriaCarta.objects.create(empresa=self.emp, nombre="Platos")
        lasana = ItemCarta.objects.create(empresa=self.emp, categoria=cat, receta=self.lasana, nombre="Lasaña", precio=D("21600"))
        cajero = User.objects.create_user("cajero")
        abrir_turno(self.punto, cajero)
        fp = FormaPago.objects.create(empresa=self.emp, nombre="Efectivo", es_credito=False)
        for personas in (2, 3):
            v = nueva_venta(self.punto, cajero)
            v.personas = personas
            v.save(update_fields=["personas"])
            agregar(v, lasana, 2)
            cerrar(v, [{"forma": "EFE", "valor": "43200", "forma_pago": fp}], cajero)

    def test_informes(self):
        from inventario import informes_restaurante as IR

        self.vender()
        entrada(self.carne, 5, 23000, "COM")  # la carne sube de 20.000 a 23.000 el kilo (+15 %)
        salida(self.tomate, 1, "BAJ")  # 1 kilo de tomate a la basura
        hoy = timezone.localdate()
        r = IR.resumen(self.emp, hoy, hoy)
        self.assertEqual((r["cuentas"], r["comensales"]), (2, 5))
        self.assertEqual(r["costo_teorico"], D("17900"))  # 4 porciones × 4.475
        # Real = inicial + compras − final: incluye la merma, la producción y lo que quedó en proceso
        self.assertEqual(r["costo_real"], (r["inventario_inicial"] + r["compras"] - r["inventario_final"]).quantize(D("1")))
        self.assertEqual(r["ventas_netas"], D("80000.00"))  # 4 × 21.600 / 1,08
        self.assertEqual(r["ticket_comensal"], D("16000"))
        self.assertEqual(r["food_cost_teorico"], D("22.38"))

        m = IR.ingenieria_menu(self.emp, hoy, hoy)
        plato = m["platos"][0]
        from inventario.recetas import costear

        c = costear(self.lasana)
        self.assertEqual((plato["item"], plato["unidades"], plato["costo"]),
                         ("Lasaña", D("4"), (c.subtotal / c.porciones).quantize(D("0.01"))))  # con la carne ya a 23.000
        self.assertEqual(plato["clase"], "Estrella")  # único plato: popular y con el margen promedio

        c = IR.precios_compra(self.emp, hoy, hoy)
        carne = next(x for x in c["productos"] if x["producto"] == "Carne molida")
        self.assertEqual((carne["ultimo"], carne["anterior"], carne["variacion_pct"], carne["alerta"]),
                         (D("23000.00"), D("20000.00"), D("15.00"), True))
        self.assertEqual(carne["recetas"][0]["receta"], "Lasaña")

        inv = IR.rotacion(self.emp, hoy, hoy, cobertura_dias=7)
        tomate = next(x for x in inv["productos"] if x["producto"] == "Tomate para salsa")
        self.assertEqual(tomate["mermas"], D("4000.00"))
        self.assertGreater(tomate["pedido_sugerido"], 0)

        t = IR.ventas_tiempo(self.emp, hoy, hoy)
        self.assertEqual((t["por_canal"][0]["cuentas"], t["por_canal"][0]["comensales"]), (2, 5))

    def test_api(self):
        self.vender()
        P.usuario("dueno", self.emp.organizacion, accesos=[(self.emp, "CON")])
        r = P.cliente("dueno", self.emp).get("/api/inventario/informes/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.data) >= {"resumen", "menu", "compras", "inventario", "tiempo", "puntos"}, True)
        self.assertEqual(P.cliente("dueno", self.emp).get("/api/inventario/informes/?desde=2026-12-31&hasta=2026-01-01").status_code, 400)
