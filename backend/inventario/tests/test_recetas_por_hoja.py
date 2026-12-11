"""Formato «una hoja por receta»: BASE INGREDIENTES + hojas de platos y subrecetas (datos ficticios)."""
import io
from decimal import Decimal

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from inventario.models import ProductoEmpresa, Receta
from inventario.recetas import costear
from inventario.recetas_por_hoja import grupo_sugerido, importar


def hoja_receta(wb, nombre, titulo, precio, lineas, columna=6):
    ws = wb.create_sheet(nombre)
    ws.cell(2, 5, titulo)
    ws.cell(4, 5, "PRECIO DE VENTA AL PÚBLICO")
    ws.cell(4, 7, precio)
    ws.cell(5, 5, "IMPUESTOS %")
    ws.cell(5, 7, 0)
    ws.cell(14, 5, "Nombre del producto")
    ws.cell(14, 7, "Cantidad")
    ws.cell(15, 7, "Gramos/ml")
    for i, (ing, cant, und) in enumerate(lineas, start=16):
        ws.cell(i, columna, ing)
        ws.cell(i, 7, cant)
        ws.cell(i, 8, und)
    fin = 16 + len(lineas)
    ws.cell(fin, 9, "Coste Total")
    ws.cell(fin + 5, 6, "CUADRO DE COMPARACION")  # debajo del total no es receta
    ws.cell(fin + 5, 7, 999)
    ws.cell(fin + 5, 8, 5)


def libro():
    wb = openpyxl.Workbook()
    base = wb.active
    base.title = "BASE INGREDIENTES"
    base.append(["Ingredientes"])
    base.append(["COD. ING", "INGREDIENTE", "UD.MEDIDA", "COSTE UD.MEDIDA", "FORMATO COMPRA", "FORMATO DE COMPRA",
                 "PRECIO UD.COMPRA", "PROVEEDOR"])
    base.append(["MP001", "PESCADO BLANCO", "gr", 40, "gr", 1000, 40000, "Pesquera Ficticia"])
    base.append(["MP002", "LIMON TAHITI", "gr", 5, "gr", 1000, 5000, "Plaza"])
    base.append(["MP003", "SAL ", "gr", 2, "gr", 1000, 2000, "Abarrotes Ficticios"])
    base.append(["MP004", "PAN DE PRUEBA", "ud", 800, "ud", 10, 8000, "Panadería"])
    hoja_receta(wb, "SUB-SALSA LIMON", "SUB-SALSA LIMON", None, [("LIMON TAHITI", 100, "gr"), ("SAL ", 10, "gr")])
    hoja_receta(wb, "PLATO UNO", "PLATO UNO", 30000,
                [("PESCADO BLANCO", 150, "gr"), ("SUB-SALSA DE LIMON", 22, "ml"), ("PAN DE PRUEBA", 1, "ud")], columna=5)
    hoja_receta(wb, "PLATO DOS", "PLATO UNO", 20000, [("SAL ", 3, "gr"), ("INGREDIENTE INEXISTENTE", 5, "gr")])
    wb.create_sheet("Portada")
    buf = io.BytesIO()
    wb.save(buf)
    return SimpleUploadedFile("RECETAS.xlsx", buf.getvalue())


class RecetasPorHojaTest(TestCase):
    def setUp(self):
        self.emp = P.empresa(P.org(), "900222333", "Restaurante Ficticio")
        P.usuario("con", self.emp.organizacion, accesos=[(self.emp, "CON")])

    def test_importa_y_costea_con_subrecetas(self):
        r = importar(libro(), self.emp)
        self.assertEqual(sorted(r.recetas_creadas), ["PLATO DOS", "PLATO UNO", "SUB-SALSA LIMON"])
        self.assertEqual(len(r.productos_creados) + len(r.productos_existentes), 5)  # 4 ingredientes + la salsa
        self.assertIn("PLATO DOS · INGREDIENTE INEXISTENTE: no está en BASE INGREDIENTES ni es una subreceta.", r.errores)
        self.assertTrue(any("título de la ficha" in a and "PLATO DOS" in a for a in r.avisos))
        pescado = ProductoEmpresa.objects.get(empresa=self.emp, producto__nombre="Pescado blanco")
        self.assertEqual((pescado.producto.grupo.codigo, pescado.costo_promedio, pescado.proveedor_habitual),
                         ("PES", Decimal("40.0000"), "Pesquera Ficticia"))
        salsa = Receta.objects.get(empresa=self.emp, nombre="SUB-SALSA LIMON")
        self.assertEqual((salsa.tipo, salsa.rinde_cantidad), ("PRE", Decimal("110.000")))
        # La subreceta queda producible por orden: produce «Salsa limon» en proceso (1410), en gramos
        pr = salsa.producto_resultado
        self.assertEqual((pr.producto.nombre, pr.producto.codigo, pr.clase, pr.producto.unidad.codigo),
                         ("Salsa limon", "PRE001", "PP", "GRM"))
        self.assertIsNone(Receta.objects.get(empresa=self.emp, nombre="PLATO UNO").producto_resultado)
        plato = Receta.objects.get(empresa=self.emp, nombre="PLATO UNO")
        self.assertEqual(plato.ingredientes.filter(subreceta=salsa).count(), 1)  # «SUB-SALSA DE LIMON» = la subreceta
        c = costear(plato)
        # pescado 150 g × 40 = 6.000; salsa (520 + 10 % de margen) / 110 g × 22 g = 114; pan 800 → 6.914
        self.assertEqual(c.subtotal, Decimal("6914"))
        self.assertEqual(c.precio_carta, Decimal("30000"))
        # Reimportar no duplica
        r = importar(libro(), self.emp)
        self.assertEqual((len(r.recetas_creadas), Receta.objects.filter(empresa=self.emp).count()), (0, 3))
        self.assertEqual(plato.ingredientes.count(), 3)
        salsa.refresh_from_db()
        self.assertEqual((salsa.producto_resultado, ProductoEmpresa.objects.filter(producto__grupo__codigo="PRE").count()), (pr, 1))

    def test_formulas_sin_calcular_no_borran_las_recetas(self):
        from inventario.models import IngredienteReceta

        importar(libro(), self.emp)
        antes = IngredienteReceta.objects.count()
        wb = openpyxl.load_workbook(libro())
        for i in range(16, 19):
            wb["PLATO UNO"].cell(i, 7, f"=B{i}*1")  # fórmula guardada por openpyxl: sin valor calculado
        buf = io.BytesIO()
        wb.save(buf)
        r = importar(SimpleUploadedFile("RECETAS.xlsx", buf.getvalue()), self.emp)
        self.assertIn("fórmulas sin calcular", r.errores[0])
        self.assertEqual(IngredienteReceta.objects.count(), antes)

    def test_grupos_sugeridos(self):
        self.assertEqual([grupo_sugerido(x) for x in ("CORVINA", "QUESO BRIE", "TOCINETA", "CEBOLLA ROJA", "AZUCAR")],
                         ["PES", "LAC", "CAR", "FRU", "ABA"])

    def test_api(self):
        c = P.cliente("con", self.emp)
        r = c.post("/api/inventario/importar-recetas/", {"archivo": libro()}, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(len(r.data["recetas_creadas"]), 3)
        lista = c.get("/api/inventario/recetas/").data
        self.assertEqual({x["nombre"]: x["tipo_codigo"] for x in lista}["SUB-SALSA LIMON"], "PRE")
