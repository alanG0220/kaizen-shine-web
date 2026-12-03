"""Importar y exportar Excel desde el administrador."""
import io

import openpyxl
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from tablib import Dataset

from terceros.admin import TerceroRecurso
from terceros.models import Tercero
from tributario.admin import TarifaICARecurso
from tributario.models import TablaTarifas, TarifaICA

STORAGES_PRUEBA = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


class ExcelTest(TestCase):
    def test_importar_terceros_desde_excel(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["nit", "dv", "nombre", "tipo_persona", "responsabilidades", "ciiu", "municipio", "declarante"])
        ws.append(["900111222", "3", "Fruver SAS", "1", "O-48", "4630", "11001", 1])
        ws.append(["52123456", "1", "Juan Pérez", "2", "R-99-PN", "5611", "11001", 0])
        buf = io.BytesIO()
        wb.save(buf)
        datos = Dataset().load(buf.getvalue(), format="xlsx")
        r = TerceroRecurso().import_data(datos, dry_run=False)
        self.assertFalse(r.has_errors())
        self.assertEqual(Tercero.objects.count(), 2)
        self.assertTrue(Tercero.objects.get(nit="900111222").ficha_completa)
        # Volver a importar actualiza, no duplica
        TerceroRecurso().import_data(datos, dry_run=False)
        self.assertEqual(Tercero.objects.count(), 2)

    def test_cargar_tarifas_ica_de_una_ciudad_desde_excel(self):
        tabla = TablaTarifas.objects.get(alcance="MUN", municipio__codigo_dane="11001")
        datos = Dataset(headers=["tabla", "codigo_actividad", "descripcion", "tipo", "tarifa_por_mil"])
        datos.append([tabla.id, "4711", "Comercio al por menor en supermercados", "COM", "11.04"])
        datos.append([tabla.id, "5630", "Expendio de bebidas alcohólicas", "SER", "13.80"])
        self.assertFalse(TarifaICARecurso().import_data(datos, dry_run=False).has_errors())
        self.assertEqual(TarifaICA.objects.filter(tabla=tabla).count(), 3)

    @override_settings(STORAGES=STORAGES_PRUEBA)
    def test_botones_en_el_administrador(self):
        User.objects.create_superuser("kaizen", password="clave-larga-123")
        c = Client()
        c.login(username="kaizen", password="clave-larga-123")
        self.assertEqual(c.get("/admin/terceros/tercero/import/").status_code, 200)
        self.assertEqual(c.get("/admin/documentos/documento/export/").status_code, 200)
        self.assertEqual(c.get("/admin/tributario/tarifaica/import/").status_code, 200)
