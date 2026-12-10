"""Carga masiva de terceros (datos ficticios)."""
import io

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from terceros.models import Tercero


def xlsx(filas):
    wb = openpyxl.Workbook()
    for f in filas:
        wb.active.append(f)
    b = io.BytesIO()
    wb.save(b)
    return SimpleUploadedFile("terceros.xlsx", b.getvalue())


class ImportarTercerosTest(TestCase):
    def setUp(self):
        org = P.org()
        e = P.empresa(org, "900111000")
        P.usuario("con", org, accesos=[(e, "CON")])
        P.usuario("aux", org, accesos=[(e, "AUX")])
        self.c = P.cliente("con", e)
        self.aux = P.cliente("aux", e)
        Tercero.objects.create(nit="800000001", nombre="Ya Existe SAS", correo="viejo@ficticio.co")
        self.filas = [["LISTADO DE TERCEROS"], ["NIT", "DV", "Razón social", "Tipo persona", "Municipio", "Correo", "Declarante"],
                      ["900000017", "", "Nuevo Ficticio SAS", "Jurídica", "11001", "a@ficticio.co", "Sí"],
                      ["800000001", "", "Ya Existe SAS", "Jurídica", "05001", "nuevo@ficticio.co", ""],
                      ["1020304050", "", "Persona Ficticia", "Natural", "", "", "No"]]

    def test_carga_completa_sin_pisar_y_con_errores(self):
        r = self.c.post("/api/terceros/importar/", {"archivo": xlsx(self.filas), "registrar": "1"}, format="multipart").data
        self.assertEqual((len(r["nuevos"]), len(r["actualizados"]), r["errores"]), (2, 1, []))
        nuevo = Tercero.objects.get(nit="900000017")
        self.assertEqual((nuevo.dv, nuevo.tipo_persona, nuevo.declarante), ("1", "1", True))
        existe = Tercero.objects.get(nit="800000001")
        self.assertEqual((existe.correo, existe.municipio), ("viejo@ficticio.co", "05001"))  # no pisa, solo llena
        self.assertFalse(Tercero.objects.get(nit="1020304050").declarante)
        malo = self.filas[:2] + [["900000017", "3", "DV malo", "Jurídica", "", "", ""], ["", "", "Sin NIT", "", "", "", ""]]
        r = self.c.post("/api/terceros/importar/", {"archivo": xlsx(malo), "registrar": "1"}, format="multipart").data
        self.assertEqual(len(r["errores"]), 2)
        self.assertEqual(self.c.post("/api/terceros/importar/", {"archivo": xlsx(self.filas), "actualizar": "1"},
                                     format="multipart").status_code, 403)
        self.assertEqual(self.aux.get("/api/terceros/importar/").status_code, 403)
        self.assertEqual(self.c.get("/api/terceros/importar/").status_code, 200)
