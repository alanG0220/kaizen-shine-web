from datetime import date

from django.test import SimpleTestCase

from documentos.importador import _fecha


class FechasListadoTest(SimpleTestCase):
    def test_formatos(self):
        esperada = date(2026, 11, 5)
        for v in (46331, 46331.0, "05-11-2026", "2026-11-05 10:22:33", "5/11/26", "05-nov-2026", "2026-11-05T00:00:00"):
            self.assertEqual(_fecha(v), esperada, v)
        self.assertIsNone(_fecha("sin fecha"))
