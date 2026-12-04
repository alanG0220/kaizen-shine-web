"""Carga de la carta del POS desde Excel y desde las recetas (datos ficticios)."""
import io
from decimal import Decimal

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from inventario.models import ProductoEmpresa, ProductoMaestro, Receta
from pos.models import CategoriaCarta, ItemCarta, Venta


def excel(filas, encabezado=("Categoría", "Nombre", "Precio", "Código", "Impoconsumo %", "IVA %", "Tipo")):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["CARTA RESTAURANTE FICTICIO"])
    ws.append(list(encabezado))
    for f in filas:
        ws.append(list(f))
    b = io.BytesIO()
    wb.save(b)
    return SimpleUploadedFile("carta.xlsx", b.getvalue())


class CargaCartaTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900222333")
        P.usuario("con", self.org, accesos=[(self.e, "CON")])
        self.c = P.cliente("con", self.e)
        self.ceviche = Receta.objects.create(empresa=self.e, nombre="Ceviche de la casa", precio_carta=32000)
        maestro = ProductoMaestro.objects.get(nombre="Cerveza")
        self.cerveza = ProductoEmpresa.objects.create(empresa=self.e, producto=maestro, clase="RV", codigo_programa="CV01")

    def test_excel_cruza_recetas_productos_y_crea_lo_que_falta(self):
        archivo = excel([
            ("Entradas", "CEVICHE DE LA CASA", 33000, "", 8, None, "plato"),
            ("Bebidas", "Cerveza nacional", "7.500", "CV01", None, None, "producto"),
            ("Vinos", "Vino tinto ficticio botella", 95000, "VT9", 0, 19, "producto"),
            ("Fuertes", "Plato sin receta", 41000, None, None, None, None),
        ])
        r = self.c.post("/api/pos/config/carta/importar/", {"archivo": archivo, "impoconsumo": "0"}, format="multipart").data
        self.assertEqual((len(r["creados"]), r["recetas_borrador"], r["productos_nuevos"], r["errores"]),
                         (4, ["Plato sin receta"], ["Vino tinto ficticio botella"], []))
        ceviche = ItemCarta.objects.get(empresa=self.e, receta=self.ceviche)
        self.assertEqual((ceviche.precio, ceviche.tarifa_inc, ceviche.categoria.nombre), (Decimal("33000"), Decimal("8"), "Entradas"))
        cerveza = ItemCarta.objects.get(empresa=self.e, producto=self.cerveza)
        self.assertEqual((cerveza.precio, cerveza.tarifa_inc), (Decimal("7500"), Decimal("0")))  # sin columna: el valor por defecto
        vino = ItemCarta.objects.get(empresa=self.e, nombre="Vino tinto ficticio botella")
        self.assertEqual((vino.tarifa_iva, vino.tarifa_inc, vino.producto.clase), (Decimal("19"), Decimal("0"), "RV"))
        # Reimportar actualiza sin duplicar
        r = self.c.post("/api/pos/config/carta/importar/", {"archivo": excel([("Entradas", "Ceviche de la casa", 34000)])},
                        format="multipart").data
        self.assertEqual((r["creados"], r["actualizados"]), ([], ["Ceviche de la casa"]))
        self.assertEqual(ItemCarta.objects.filter(empresa=self.e).count(), 4)
        self.assertEqual(CategoriaCarta.objects.filter(empresa=self.e).count(), 4)

    def test_columna_receta_cuando_el_nombre_de_la_carta_es_distinto(self):
        enc = ("Categoría", "Nombre", "Precio", "Código", "Impoconsumo %", "IVA %", "Tipo", "Receta")
        r = self.c.post("/api/pos/config/carta/importar/", {"archivo": excel(
            [("Entradas", "Ceviche especial del chef", 35000, None, 0, None, "plato", "CEVICHE DE LA CASA")], enc)},
            format="multipart").data
        self.assertEqual((r["creados"], r["recetas_borrador"]), (["Ceviche especial del chef"], []))
        self.assertEqual(ItemCarta.objects.get(empresa=self.e).receta, self.ceviche)
        self.ceviche.refresh_from_db()
        self.assertEqual(self.ceviche.precio_carta, Decimal("35000"))  # la carta corrige el precio de la receta
        r = self.c.post("/api/pos/config/carta/importar/", {"archivo": excel(
            [("Entradas", "Otro plato", 1000, None, 0, None, "plato", "NO EXISTE")], enc)}, format="multipart").data
        self.assertIn("no existe la receta", r["errores"][0])
        self.assertEqual(Receta.objects.filter(empresa=self.e).count(), 1)

    def test_mismo_producto_en_mesa_y_para_llevar(self):
        enc = ("Categoría", "Nombre", "Precio", "Código", "Impoconsumo %", "IVA %", "Tipo", "Vincular con")
        r = self.c.post("/api/pos/config/carta/importar/", {"archivo": excel([
            ("Tintos", "Tinto ficticio Malbec", 120000, "", 0, None, "producto", ""),
            ("Para llevar", "Tinto ficticio Malbec (para llevar)", 90000, "", 0, None, "producto", "Tinto ficticio Malbec"),
            ("Bebidas", "Cerveza de la casa", 8000, "CV01", 0, None, "producto", ""),
            ("Para llevar", "Cerveza (para llevar)", 6000, "", 0, None, "producto", "Cerveza de la casa"),
        ], enc)}, format="multipart").data
        self.assertEqual((len(r["creados"]), r["productos_nuevos"], r["errores"]), (4, ["Tinto ficticio Malbec"], []))
        mesa, llevar = (ItemCarta.objects.get(empresa=self.e, nombre=n) for n in
                        ("Tinto ficticio Malbec", "Tinto ficticio Malbec (para llevar)"))
        self.assertEqual((mesa.producto_id, llevar.precio), (llevar.producto_id, Decimal("90000")))
        self.assertEqual(ItemCarta.objects.get(empresa=self.e, nombre="Cerveza (para llevar)").producto, self.cerveza)

    def test_impuesto_por_canal_y_listas_de_precios(self):
        enc = ("Categoría", "Nombre", "Precio", "Código", "Impoconsumo %", "IVA %", "Tipo", "Vincular con",
               "Impuesto mesa", "Impuesto para llevar", "Impuesto domicilio", "Precio para llevar", "Precio domicilio")
        r = self.c.post("/api/pos/config/carta/importar/", {"archivo": excel([
            ("Vinos", "Tinto ficticio", 108000, "", 8, 19, "producto", "", "Impoconsumo", "IVA", "IVA", 119000, None),
            ("Tienda", "Cerveza tienda", 6000, "CV01", None, None, "producto", "", "Ninguno", "Ninguno", "Ninguno", 5500, 7000),
            ("Tienda", "Malo", 1000, "", None, None, "producto", "", "Gratis", "", "", None, None),
        ], enc)}, format="multipart").data
        self.assertIn("no reconocido", " ".join(r["errores"]))
        r = self.c.post("/api/pos/config/carta/importar/", {"archivo": excel([
            ("Vinos", "Tinto ficticio", 108000, "", 8, 19, "producto", "", "Impoconsumo", "IVA", "IVA", 119000, None),
            ("Tienda", "Cerveza tienda", 6000, "CV01", None, None, "producto", "", "Ninguno", "Ninguno", "Ninguno", 5500, 7000),
        ], enc)}, format="multipart").data
        self.assertEqual((r["errores"], r["listas"]), ([], ["Para llevar", "Domicilio"]))
        vino = ItemCarta.objects.get(empresa=self.e, nombre="Tinto ficticio")
        self.assertEqual((vino.tarifa_inc, vino.tarifa_iva, vino.impuesto_mesa, vino.impuesto_llevar), (8, 19, "INC", "IVA"))
        self.assertEqual(vino.precios_lista.get().precio, Decimal("119000"))
        cerveza = ItemCarta.objects.get(empresa=self.e, nombre="Cerveza tienda")
        self.assertEqual((cerveza.tarifa_inc, cerveza.impuesto(Venta.Canal.MESA)), (0, (0, 0)))
        self.assertEqual(sorted(p.precio for p in cerveza.precios_lista.all()), [Decimal("5500"), Decimal("7000")])
        opciones = self.c.get("/api/pos/config/catalogos/").data
        self.assertEqual({o["nombre"] for o in opciones["listas"]}, {"Para llevar", "Domicilio"})

    def test_error_no_guarda_nada(self):
        r = self.c.post("/api/pos/config/carta/importar/", {"archivo": excel([("A", "Bueno", 1000), ("A", "Malo", "gratis")])},
                        format="multipart").data
        self.assertTrue(r["errores"])
        self.assertFalse(ItemCarta.objects.filter(empresa=self.e).exists())
        r = self.c.post("/api/pos/config/carta/importar/", {"archivo": excel([], encabezado=("Hola", "Mundo"))}, format="multipart").data
        self.assertIn("encabezados", r["errores"][0])

    def test_desde_recetas_y_plantilla(self):
        Receta.objects.create(empresa=self.e, nombre="Sin precio")
        r = self.c.post("/api/pos/config/carta/desde-recetas/", {"categoria": "Platos", "impoconsumo": "0"}, format="json").data
        self.assertEqual((r["creados"], len(r["errores"])), (["Ceviche de la casa"], 1))
        self.assertEqual(self.c.post("/api/pos/config/carta/desde-recetas/", {}, format="json").data["creados"], [])
        r = self.c.get("/api/pos/config/carta/plantilla/")
        self.assertEqual(r.status_code, 200)
        P.usuario("aux", self.org, accesos=[(self.e, "AUX")])
        aux = P.cliente("aux", self.e)
        self.assertEqual(aux.post("/api/pos/config/carta/desde-recetas/", {}, format="json").status_code, 403)
