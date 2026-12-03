"""Grupos del FORMATO DE RECETAS 2.0, códigos automáticos por grupo, costeo de recetas e importación."""
import io
from decimal import Decimal

import openpyxl
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from inventario.models import GrupoInventario, IngredienteReceta, ProductoEmpresa, ProductoMaestro, Receta, UnidadMedida
from inventario.recetas import ErrorCosteo, convertir, costear, importar_materias_primas


def u(codigo):
    return UnidadMedida.objects.get(codigo=codigo)


class GruposYCodigosTest(TestCase):
    def test_grupos_del_formato_con_prefijo(self):
        nombres = list(GrupoInventario.objects.filter(organizacion=None).values_list("prefijo", "nombre"))
        for esperado in [("CAR", "Cárnicos"), ("POL", "Pollos y aves"), ("PES", "Pescados y mariscos"), ("LAC", "Lácteos"),
                         ("AGU", "Aguas y gaseosas"), ("LIC", "Licores"), ("VIN", "Vinos"), ("CER", "Cervezas"),
                         ("ABA", "Abarrotes"), ("FRU", "Frutas y verduras")]:
            self.assertIn(esperado, nombres)
        self.assertFalse(GrupoInventario.objects.filter(codigo__in=["PROT", "PANA", "SALS"]).exists())
        self.assertFalse(GrupoInventario.objects.get(prefijo="ASE").es_materia_prima)

    def test_catalogo_inicial_recodificado(self):
        self.assertEqual(ProductoMaestro.objects.get(nombre="Pechuga de pollo").codigo, "POL001")
        self.assertEqual(ProductoMaestro.objects.get(nombre="Lomo de res").codigo, "CAR002")
        self.assertEqual(ProductoMaestro.objects.get(nombre="Camarón").grupo.prefijo, "PES")
        self.assertEqual(ProductoMaestro.objects.get(nombre="Cerveza").codigo, "CER001")
        self.assertFalse(ProductoMaestro.objects.filter(codigo__startswith="PROT").exists())

    def test_codigo_automatico_al_crear_en_el_grupo(self):
        car = GrupoInventario.objects.get(prefijo="CAR")
        ultimo = car.ultimo_consecutivo
        a = ProductoMaestro.objects.create(nombre="Punta de anca", grupo=car, unidad=u("KGM"))
        b = ProductoMaestro.objects.create(nombre="Costilla de res", grupo=car, unidad=u("KGM"))
        self.assertEqual(a.codigo, f"CAR{ultimo + 1:03d}")
        self.assertEqual(b.codigo, f"CAR{ultimo + 2:03d}")
        # Borrar no libera el código: nunca se reutiliza
        b.delete()
        c = ProductoMaestro.objects.create(nombre="Sobrebarriga", grupo=car, unidad=u("KGM"))
        self.assertEqual(c.codigo, f"CAR{ultimo + 3:03d}")
        # Cambiar de grupo no cambia el código (identidad estable para SIIGO / World Office)
        c.grupo = GrupoInventario.objects.get(prefijo="POL")
        c.save()
        c.refresh_from_db()
        self.assertEqual(c.codigo, f"CAR{ultimo + 3:03d}")

    def test_prefijo_unico(self):
        g = GrupoInventario(organizacion=P.org(), codigo="CARX", nombre="Otro cárnico", prefijo="car")
        with self.assertRaises(ValidationError):
            g.full_clean()


class CosteoTest(TestCase):
    def setUp(self):
        self.emp = P.empresa(P.org(), "901000111", "Wiki")
        car = GrupoInventario.objects.get(prefijo="CAR")
        self.carne = ProductoEmpresa.objects.create(
            empresa=self.emp, producto=ProductoMaestro.objects.create(nombre="Alitas", grupo=car, unidad=u("KGM")),
            costo_promedio=Decimal("20000"))  # $20.000 el kilo
        self.vino = ProductoEmpresa.objects.create(
            empresa=self.emp, producto=ProductoMaestro.objects.get(nombre="Cerveza"), costo_promedio=Decimal("3000"))
        self.vino.producto.unidad = u("BO")
        self.vino.producto.save()

    def receta(self, **kw):
        return Receta.objects.create(empresa=self.emp, nombre=kw.pop("nombre", "Alitas BBQ"), **kw)

    def ing(self, receta, unidad, bruto, neto=None, producto=None, subreceta=None):
        return IngredienteReceta.objects.create(receta=receta, producto=producto, subreceta=subreceta, unidad=u(unidad),
                                                cantidad_bruta=Decimal(bruto),
                                                cantidad_neta=None if neto is None else Decimal(neto))

    def test_conversion_de_unidades(self):
        self.assertEqual(convertir(200, u("GRM"), u("KGM")), Decimal("0.2"))
        self.assertEqual(convertir(1, u("LBR"), u("GRM")), Decimal("500"))
        self.assertEqual(convertir(1, u("BO"), u("TRG")), Decimal("25"))
        with self.assertRaises(ErrorCosteo):
            convertir(1, u("KGM"), u("LTR"))

    def test_costeo_como_el_formato_pero_con_unidades(self):
        r = self.receta(precio_carta=Decimal("32400"))
        self.ing(r, "GRM", 400, 320, producto=self.carne)  # 400 g a $20.000/kg = $8.000 (el Excel daba $8.000.000)
        c = costear(r)
        linea = c.lineas[0]
        self.assertEqual(linea.costo, Decimal("8000"))
        self.assertEqual(linea.rendimiento, Decimal("0.8000"))
        self.assertEqual(c.subtotal, Decimal("8000"))
        self.assertEqual(c.adicionales, Decimal("480"))  # 6 %
        self.assertEqual(c.cif, Decimal("2800"))  # 35 %
        self.assertEqual(c.total, Decimal("11280"))
        self.assertEqual(c.precio_sugerido, Decimal("48730"))  # × 4,32
        self.assertEqual(c.precio_carta_neto, Decimal("30000"))  # sin impoconsumo 8 %
        self.assertEqual(c.costo_pct_carta, Decimal("26.67"))
        self.assertEqual(c.peso_total_g, Decimal("320"))

    def test_subreceta_y_porciones(self):
        salsa = self.receta(nombre="Salsa BBQ", tipo="PRE", rinde_cantidad=Decimal("1"), rinde_unidad=u("KGM"),
                            porcentaje_adicionales=0, porcentaje_cif=0)
        self.ing(salsa, "KGM", "0.5", producto=self.carne)  # salsa de $10.000 por kilo
        plato = self.receta(porciones=Decimal("2"), porcentaje_adicionales=0, porcentaje_cif=0)
        self.ing(plato, "GRM", 400, producto=self.carne)  # 8.000
        self.ing(plato, "GRM", 100, subreceta=salsa)  # 1.000
        c = costear(plato)
        self.assertEqual(c.subtotal, Decimal("9000"))
        self.assertEqual(c.costo_porcion, Decimal("4500"))

    def test_ciclos_y_validaciones(self):
        a = self.receta(nombre="A", tipo="PRE", rinde_cantidad=1, rinde_unidad=u("KGM"))
        b = self.receta(nombre="B", tipo="PRE", rinde_cantidad=1, rinde_unidad=u("KGM"))
        self.ing(a, "GRM", 10, subreceta=b)
        self.ing(b, "GRM", 10, subreceta=a)
        with self.assertRaises(ErrorCosteo):
            costear(a)
        mal = IngredienteReceta(receta=a, unidad=u("GRM"), cantidad_bruta=1)
        with self.assertRaises(ValidationError):
            mal.full_clean()
        aprobada = Receta(empresa=self.emp, nombre="X", estado="APR")
        with self.assertRaises(ValidationError):
            aprobada.full_clean()

    def test_codigo_de_receta_automatico_por_empresa(self):
        self.assertEqual(self.receta().codigo, "REC0001")
        self.assertEqual(self.receta(nombre="Otra").codigo, "REC0002")
        otra = P.empresa(self.emp.organizacion, "901000222")
        self.assertEqual(Receta.objects.create(empresa=otra, nombre="Z").codigo, "REC0001")

    def test_api_requiere_modulo_costos(self):
        P.usuario("con", self.emp.organizacion, accesos=[(self.emp, "CON")])
        r = self.receta()
        self.ing(r, "GRM", 400, producto=self.carne)
        c = P.cliente("con", self.emp)
        self.assertEqual(c.get(f"/api/inventario/recetas/{r.id}/costeo/").data["subtotal"], Decimal("8000"))
        self.assertEqual(c.get("/api/inventario/recetas/").data[0]["codigo"], "REC0001")
        solo_pos = P.empresa(self.emp.organizacion, "901000999", modulos=["POS"])
        P.usuario("pos", self.emp.organizacion, accesos=[(solo_pos, "CON")])
        self.assertEqual(P.cliente("pos", solo_pos).get("/api/inventario/recetas/").status_code, 403)


class ImportacionFormatoTest(TestCase):
    """Hoja MATERIAS PRIMAS con la misma estructura del FORMATO DE RECETAS 2.0."""

    def setUp(self):
        self.emp = P.empresa(P.org(), "901000111", "Wiki")
        P.usuario("con", self.emp.organizacion, accesos=[(self.emp, "CON")])

    def libro(self, filas):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "MATERIAS PRIMAS"
        ws.cell(15, 1, "CODIGO SISTEMA")
        for i, fila in enumerate(filas, start=16):
            for j, v in enumerate(fila, start=1):
                ws.cell(i, j, v)
        buf = io.BytesIO()
        wb.save(buf)
        return SimpleUploadedFile("FORMATO_DE_RECETAS.xlsx", buf.getvalue())

    def test_importa_con_codigos_automaticos_y_costo(self):
        archivo = self.libro([
            (None, "CARNE", "KILO", 20000, "KILO", None, "Proveedor X", "WIKI", "Carnicos "),
            (None, "Lomo de res", "LIBRA", 15000, "LIBRA", None, None, None, "Carnicos "),  # ya existe en el catálogo
            (None, "AGUARDIENTE", "BOTELLA", 45000, "BOTELLA", None, None, None, "Licores "),
            (None, "Cosa rara", "KILO", 1, None, None, None, None, "Grupo inexistente"),
        ])
        r = importar_materias_primas(archivo, self.emp)
        self.assertEqual(len(r.creados), 2)
        self.assertTrue(r.creados[0].startswith("CAR"))
        self.assertTrue(r.creados[1].startswith("LIC001"))
        self.assertEqual(r.existentes, ["CAR002 Lomo de res"])
        self.assertEqual(len(r.errores), 1)
        lomo = ProductoEmpresa.objects.get(empresa=self.emp, producto__codigo="CAR002")
        self.assertEqual(lomo.costo_promedio, Decimal("30000"))  # $15.000 la libra = $30.000 el kilo
        carne = ProductoEmpresa.objects.get(empresa=self.emp, producto__nombre="Carne")
        self.assertEqual((carne.costo_promedio, carne.proveedor_habitual), (Decimal("20000"), "Proveedor X"))

    def test_api_de_importacion(self):
        c = P.cliente("con", self.emp)
        r = c.post("/api/inventario/importar-materias-primas/",
                   {"archivo": self.libro([(None, "Tomate", "KILO", 4000, None, None, None, None, "Frutas y Verduras")])},
                   format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["existentes"], ["FRU004 Tomate chonto"])
