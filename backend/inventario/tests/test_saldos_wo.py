"""Saldos iniciales de inventario desde el informe de World Office (datos ficticios)."""
import io
from decimal import Decimal

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from inventario.models import MovimientoInventario, ProductoEmpresa
from inventario.produccion import existencia
from inventario.saldos_wo import importar


def informe(nit="900222333", filas=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    for t in ("Saldo de productos y valoración de inventarios", "RESTAURANTE FICTICIO SAS", nit, "Lunes, 30 de noviembre de 2026"):
        ws.append([t])
    ws.append(["Código producto", "Nombre producto", "Referencia de fábrica", "Unidad de medida", "Categoría de inventario",
               "Total en productos", "Valor unitario aproximado", "Valor total aproximado"])
    for f in filas or [
        ("MP900", "PESCADO BLANCO", None, "gramo", "ALIMENTOS", 2000, 40, 80000),
        ("VT900", "VINO TINTO DE PRUEBA 750ML", "PROVEEDOR X", "unidad", "TINTOS", 6, 30000, 180000),
        ("DS900", "RON DE PRUEBA", None, "unidad", "DESTILADOS", 0, 50000, 0),
    ]:
        ws.append(list(f))
    ws.append(["Total General"])
    ws.append([None])
    ws.append(["Procesado en: diciembre 04 2026 14:03"])
    buf = io.BytesIO()
    wb.save(buf)
    return SimpleUploadedFile("Saldos_de_inventario.xlsx", buf.getvalue())


class SaldosWOTest(TestCase):
    def setUp(self):
        self.e = P.empresa(P.org(), "900222333", "Restaurante Ficticio")
        P.usuario("con", self.e.organizacion, accesos=[(self.e, "CON")])

    def test_vista_previa_y_carga(self):
        r = importar(informe(), self.e)
        self.assertEqual((r.filas, len(r.productos_nuevos), r.valor_total, r.errores), (3, 3, Decimal("260000"), []))
        self.assertFalse(MovimientoInventario.objects.exists())
        r = importar(informe(), self.e, registrar=True)
        self.assertEqual((r.registrados, len(r.omitidos)), (2, 1))
        vino = ProductoEmpresa.objects.get(empresa=self.e, codigo_programa="VT900")
        self.assertEqual((vino.clase, vino.producto.grupo.codigo, existencia(vino), vino.costo_promedio),
                         ("RV", "VIN", Decimal("6"), Decimal("30000")))
        pescado = ProductoEmpresa.objects.get(empresa=self.e, codigo_programa="MP900")
        self.assertEqual((pescado.clase, pescado.producto.grupo.codigo), ("MP", "PES"))
        r = importar(informe(), self.e, registrar=True)  # no se carga dos veces
        self.assertTrue(r.errores and r.registrados == 0)
        self.assertEqual(existencia(vino), Decimal("6"))

    def test_nit_distinto_no_registra(self):
        r = importar(informe(nit="800111000"), self.e, registrar=True)
        self.assertEqual(r.registrados, 0)
        self.assertIn("NIT 800111000", r.errores[0])
        self.assertFalse(MovimientoInventario.objects.exists())

    def test_api(self):
        c = P.cliente("con", self.e)
        r = c.post("/api/inventario/importar-saldos-wo/", {"archivo": informe()}, format="multipart")
        self.assertEqual((r.status_code, r.data["registrados"]), (200, 0))
        r = c.post("/api/inventario/importar-saldos-wo/", {"archivo": informe(), "registrar": "1"}, format="multipart")
        self.assertEqual(r.data["registrados"], 2)
        self.assertEqual(len(c.get("/api/inventario/existencias/").data), 2)
