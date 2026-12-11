"""
Producción en cocina: materia prima → en proceso → terminado, merma, ensamble, kárdex y venta en el POS.

Caso: salsa BBQ (preparación, rinde 2 kg) que se produce por adelantado y se usa en las alitas;
lasaña producida en porciones (producto terminado) que se vende en el POS; combo ensamblado con empaque.
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from config import pruebas as P
from empresas.models import CuentaPUC, FormaPago, Sede
from inventario.models import (
    GrupoInventario, IngredienteReceta, MovimientoInventario, ProductoEmpresa, ProductoMaestro, Receta, UnidadMedida,
)
from inventario.produccion import (
    ErrorProduccion, anular, ensamblar, entrada, existencia, explotar, iniciar, planear, terminar,
)

D = Decimal
u = lambda c: UnidadMedida.objects.get(codigo=c)


class ProduccionTest(TestCase):
    def setUp(self):
        self.emp = P.empresa(P.org(), "901000111", "Wiki")
        for codigo, nombre in [("14050501", "Materias primas"), ("14100501", "Productos en proceso"),
                               ("14300501", "Productos terminados"), ("14600501", "Envases y empaques")]:
            CuentaPUC.objects.create(empresa=self.emp, codigo=codigo, nombre=nombre)
        g = lambda p: GrupoInventario.objects.get(prefijo=p)

        def prod(nombre, grupo, unidad, clase="MP"):
            m = ProductoMaestro.objects.create(nombre=nombre, grupo=g(grupo), unidad=u(unidad))
            return ProductoEmpresa.objects.create(empresa=self.emp, producto=m, clase=clase)

        self.tomate = prod("Tomate para salsa", "FRU", "KGM")
        self.panela = prod("Panela", "ABA", "KGM")
        self.pasta = prod("Pasta lasaña", "ABA", "KGM")
        self.carne = prod("Carne molida", "CAR", "KGM")
        self.caja = prod("Caja kraft", "EMP", "94", "EM")
        entrada(self.tomate, 10, 4000, "COM")
        entrada(self.panela, 5, 6000, "COM")
        entrada(self.pasta, 5, 12000, "COM")
        entrada(self.carne, 10, 20000, "COM")
        entrada(self.caja, 100, 500, "COM")
        # Salsa BBQ: preparación producida por adelantado (producto en proceso)
        self.salsa_pp = prod("Salsa BBQ casera", "ABA", "KGM", "PP")
        self.salsa = Receta.objects.create(empresa=self.emp, nombre="Salsa BBQ", tipo="PRE", rinde_cantidad=2,
                                           rinde_unidad=u("KGM"), producto_resultado=self.salsa_pp)
        IngredienteReceta.objects.create(receta=self.salsa, producto=self.tomate, unidad=u("KGM"), cantidad_bruta=D("2"))
        IngredienteReceta.objects.create(receta=self.salsa, producto=self.panela, unidad=u("GRM"), cantidad_bruta=D("500"))
        # Lasaña: plato de 10 porciones producido por adelantado (producto terminado, en porciones)
        self.lasana_pt = prod("Lasaña porción", "ABA", "94", "PT")
        self.lasana = Receta.objects.create(empresa=self.emp, nombre="Lasaña", porciones=10, producto_resultado=self.lasana_pt)
        IngredienteReceta.objects.create(receta=self.lasana, producto=self.pasta, unidad=u("GRM"), cantidad_bruta=D("1000"))
        IngredienteReceta.objects.create(receta=self.lasana, producto=self.carne, unidad=u("KGM"), cantidad_bruta=D("1.5"))
        IngredienteReceta.objects.create(receta=self.lasana, subreceta=self.salsa, unidad=u("GRM"), cantidad_bruta=D("500"))

    def asiento(self, orden, etapa):
        """{cuenta (4 dígitos): (débitos, créditos)} sumando los movimientos de la misma cuenta."""
        r = {}
        for a in orden.asiento.filter(etapa=etapa).select_related("cuenta"):
            d, c = r.get(a.cuenta.codigo[:4], (0, 0))
            r[a.cuenta.codigo[:4]] = (d + a.debito, c + a.credito)
        return r

    def test_costo_promedio_ponderado(self):
        entrada(self.tomate, 10, 6000, "COM")  # 10 a 4.000 + 10 a 6.000
        self.tomate.refresh_from_db()
        self.assertEqual(self.tomate.costo_promedio, D("5000"))
        self.assertEqual(existencia(self.tomate), D("20"))

    def test_produccion_de_salsa_con_merma(self):
        orden = planear(self.salsa, 4)  # 4 kg = 2 veces la receta
        comp = {c.producto.producto.nombre: c.cantidad for c in orden.componentes.select_related("producto__producto")}
        self.assertEqual(comp, {"Tomate para salsa": D("4"), "Panela": D("1")})
        r = iniciar(orden)
        self.assertEqual(orden.costo_total, D("22000"))  # 4 × 4.000 + 1 × 6.000
        self.assertEqual(self.asiento(orden, "inicio"), {"1410": (D("22000"), 0), "1405": (0, D("22000"))})
        self.assertEqual(existencia(self.tomate), D("6"))
        r = terminar(orden, D("3.5"))  # se obtuvieron 3,5 kg: merma 12,5 %
        self.assertEqual(orden.merma_pct, D("12.50"))
        self.assertEqual(orden.costo_unitario.quantize(D("0.01")), D("6285.71"))
        self.assertTrue(any("Merma de 12,50 %" in a for a in r.avisos))
        # La salsa es producto en proceso (1410): entra y sale de la misma cuenta; no hay 1430 aún
        terminacion = list(orden.asiento.filter(etapa="terminación").values_list("debito", "credito"))
        self.assertEqual(sorted(terminacion), [(0, D("22000")), (D("22000"), 0)])
        self.assertEqual(existencia(self.salsa_pp), D("3.5"))
        self.assertEqual(orden.numero, "OP0001")

    def test_plato_usa_la_salsa_producida_y_no_sus_ingredientes(self):
        iniciar(o := planear(self.salsa, 2))
        terminar(o)
        consumo = explotar(self.lasana, 1)
        self.assertEqual(consumo[self.salsa_pp], D("0.5"))
        self.assertNotIn(self.tomate, consumo)
        lasana = planear(self.lasana, 10)  # 10 porciones
        r = iniciar(lasana)
        self.assertEqual(r.avisos, [])
        terminar(lasana, 9)  # una porción se dañó
        self.lasana_pt.refresh_from_db()
        # 1 kg pasta 12.000 + 1,5 kg carne 30.000 + 0,5 kg salsa (11.000/2 kg × 0,5 = 2.750) = 44.750 / 9 porciones
        self.assertEqual(lasana.costo_total, D("44750"))
        self.assertEqual(self.lasana_pt.costo_promedio, D("4972.2222"))
        self.assertEqual(self.asiento(lasana, "terminación")["1430"], (D("44750"), 0))

    def test_la_orden_nace_con_la_receta_estandar_y_se_ajusta_al_ejecutar(self):
        orden = planear(self.salsa, 4)
        comp = {c.producto: c for c in orden.componentes.all()}
        self.assertEqual(comp[self.tomate].cantidad_estandar, D("4"))
        # En la cocina el tomate rindió menos: se usaron 4,5 kg; la panela igual; y se agregó sal
        sal = ProductoEmpresa.objects.create(empresa=self.emp, producto=ProductoMaestro.objects.get(nombre="Sal"))
        entrada(sal, 1, 2000, "COM")
        r = iniciar(orden, ajustes={comp[self.tomate].id: D("4.5")}, adicionales=[(sal, D("0.05"))])
        tomate = orden.componentes.get(producto=self.tomate)
        self.assertEqual((tomate.cantidad_estandar, tomate.cantidad, tomate.desviacion_pct), (D("4"), D("4.5"), D("12.50")))
        self.assertEqual(orden.costo_estandar, D("22000"))
        self.assertEqual(orden.costo_total, D("24100"))  # 4,5 × 4.000 + 6.000 + 0,05 × 2.000
        self.assertEqual(existencia(self.tomate), D("5.5"))
        self.assertIn("Tomate para salsa: se usaron 4,5 contra 4 de la receta (+12,5 %).", r.avisos)
        self.assertTrue(any("Sal no está en la receta estándar" in a for a in r.avisos))
        self.assertEqual(self.salsa.ingredientes.count(), 2)  # la receta estándar no cambia
        otra = planear(self.lasana, 10)
        with self.assertRaises(ErrorProduccion):
            iniciar(otra, ajustes={tomate.id: 1})  # componente de otra orden

    def test_sin_producto_resultado_no_se_produce_y_anular(self):
        self.salsa.producto_resultado = None
        self.salsa.save()
        with self.assertRaises(ErrorProduccion):
            planear(self.salsa, 1)
        o = planear(self.lasana, 10)
        anular(o)
        with self.assertRaises(ErrorProduccion):
            iniciar(o)

    def producir_salsa_y_lasana(self):
        iniciar(s := planear(self.salsa, 2))
        terminar(s)  # 2 kg a 5.500 el kilo
        iniciar(o := planear(self.lasana, 10))
        return o

    def test_ensamble_de_subreceta_y_no_de_materia_prima(self):
        o = self.producir_salsa_y_lasana()
        terminar(o)
        base = ProductoEmpresa.objects.create(
            empresa=self.emp, clase="PP",
            producto=ProductoMaestro.objects.create(nombre="SUB- Base de lasaña empacada", grupo=GrupoInventario.objects.get(prefijo="ABA"),
                                                    unidad=u("94")))
        r = ensamblar(base, 2, [(self.lasana_pt, 1), (self.caja, 1)])
        self.assertEqual((r.orden.estado, existencia(base)), ("TER", D("2")))
        with self.assertRaisesMessage(ErrorProduccion, "subreceta"):
            ensamblar(self.caja, 1, [(self.lasana_pt, 1)])

    def test_ensamble_combo_para_la_venta(self):
        o = self.producir_salsa_y_lasana()
        terminar(o)
        combo = ProductoEmpresa.objects.create(
            empresa=self.emp, clase="PT",
            producto=ProductoMaestro.objects.create(nombre="Combo lasaña para llevar", grupo=GrupoInventario.objects.get(prefijo="ABA"),
                                                    unidad=u("94")))
        r = ensamblar(combo, 4, [(self.lasana_pt, 1), (self.caja, 1)])
        orden = r.orden
        self.assertEqual((orden.numero, orden.tipo, orden.estado), ("EN0001", "ENS", "TER"))
        costo = D("4") * D("4475") + D("4") * D("500")
        self.assertEqual(orden.costo_total, costo)
        self.assertEqual(existencia(combo), D("4"))
        self.assertEqual(existencia(self.caja), D("96"))
        a = self.asiento(orden, "ensamble")
        self.assertEqual(a["1430"][0] - a["1430"][1], costo - D("4") * D("4475"))  # entra el combo, sale la lasaña
        self.assertEqual(a["1460"], (0, D("2000")))
        with self.assertRaises(ErrorProduccion):
            ensamblar(self.tomate, 1, [(self.caja, 1)])  # una materia prima no es producto para la venta


@override_settings(POS_ENVIADOR="pos.dian.EnviadorFalso")
class VentaDeProductoTerminadoTest(ProduccionTest):
    def test_el_pos_descuenta_el_producto_terminado(self):
        from pos.models import CategoriaCarta, ItemCarta, PuntoVenta
        from pos.servicios import abrir_turno, agregar, cerrar, nueva_venta

        terminar(self.producir_salsa_y_lasana())  # 44.750 / 10 = 4.475 la porción
        sede = Sede.objects.create(empresa=self.emp, nombre="Centro", centro_costo="01")
        from facturacion_electronica.models import ConfiguracionEmisor, ResolucionNumeracion
        hoy = timezone.localdate()
        res = ResolucionNumeracion.objects.create(
            emisor=ConfiguracionEmisor.objects.create(empresa=self.emp), tipo_documento="20", numero_resolucion="1",
            fecha_resolucion=hoy, prefijo="P", desde=1, hasta=100, vigencia_desde=hoy, vigencia_hasta=hoy + timedelta(days=365))
        punto = PuntoVenta.objects.create(empresa=self.emp, sede=sede, nombre="Caja", resolucion=res, es_restaurante=False)
        item = ItemCarta.objects.create(empresa=self.emp, categoria=CategoriaCarta.objects.create(empresa=self.emp, nombre="Platos"),
                                        receta=self.lasana, nombre="Lasaña", precio=D("21600"))
        cajero = User.objects.create_user("cajero")
        abrir_turno(punto, cajero)
        v = nueva_venta(punto, cajero)
        agregar(v, item, 2)
        fp = FormaPago.objects.create(empresa=self.emp, nombre="Efectivo", es_credito=False)
        v, _, _ = cerrar(v, [{"forma": "EFE", "valor": "43200", "forma_pago": fp}], cajero)
        self.assertEqual(existencia(self.lasana_pt), D("8"))
        self.assertEqual(existencia(self.pasta), D("4"))  # la pasta salió en la producción, no en la venta
        consumo = v.consumos.get()
        self.assertEqual((consumo.producto, consumo.costo), (self.lasana_pt, D("8950")))  # 2 × 4.475
        self.assertEqual(MovimientoInventario.objects.filter(origen="VEN", referencia=v.numero).count(), 1)


class ProduccionApiTest(ProduccionTest):
    def test_flujo_por_api(self):
        P.usuario("cocina", self.emp.organizacion, accesos=[(self.emp, "AUX")])
        P.usuario("cli", cliente_de=self.emp)
        c = P.cliente("cocina", self.emp)
        o = c.post("/api/inventario/produccion/", {"receta": self.salsa.id, "cantidad": "4"}, format="json").data
        tomate = next(x for x in o["componentes"] if x["producto"] == "Tomate para salsa")
        self.assertEqual(Decimal(tomate["cantidad_estandar"]), D("4"))
        r = c.post(f"/api/inventario/produccion/{o['id']}/iniciar/", {"ajustes": {str(tomate["id"]): "4.4"}}, format="json")
        self.assertEqual(r.data["estado"], "PRO")
        self.assertTrue(r.data["avisos"])
        r = c.post(f"/api/inventario/produccion/{o['id']}/terminar/", {"cantidad_real": "3.8"}, format="json")
        self.assertEqual((r.data["estado"], r.data["merma_pct"]), ("TER", D("5.00")))
        ex = {x["nombre"]: x for x in c.get("/api/inventario/existencias/").data}
        self.assertEqual(Decimal(ex["Salsa BBQ casera"]["existencia"]), D("3.8"))
        recetas = {x["nombre"]: x for x in c.get("/api/inventario/recetas/").data}
        self.assertEqual(recetas[self.salsa.nombre]["produce"]["nombre"], "Salsa BBQ casera")
        otra = c.post("/api/inventario/produccion/", {"receta": self.salsa.id, "cantidad": "2"}, format="json").data
        self.assertEqual(c.post(f"/api/inventario/produccion/{otra['id']}/anular/").data["estado"], "ANU")
        r = c.post(f"/api/inventario/produccion/{o['id']}/anular/")  # ya terminada: no se anula
        self.assertIn("Solo se anula", r.data["error"])
        todos = c.get("/api/inventario/existencias/?todos=1").data
        self.assertGreater(len(todos), len(ex))  # incluye activos sin movimientos
        self.assertEqual(P.cliente("cli", self.emp).post("/api/inventario/produccion/", {"receta": self.salsa.id,
                                                                                          "cantidad": 1}, format="json").status_code, 403)
