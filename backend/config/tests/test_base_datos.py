import os
from pathlib import Path
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.base_datos import configuracion

BUENA = "postgresql://postgres.abc:Clave123@aws-0-us-east-1.pooler.supabase.com:5432/postgres"


class BaseDatosTest(SimpleTestCase):
    def leer(self, valor):
        with mock.patch.dict(os.environ, {"DATABASE_URL": valor}):
            return configuracion(Path("."))

    def test_tolera_errores_de_pegado(self):
        for valor in (BUENA, f' "{BUENA}"\n', f"DATABASE_URL={BUENA}",
                      BUENA.replace(":Clave123@", ":[Clave123]@")):
            r = self.leer(valor)
            self.assertEqual((r["HOST"], r["PASSWORD"], r["NAME"]), ("aws-0-us-east-1.pooler.supabase.com", "Clave123", "postgres"))

    def test_explica_sin_mostrar_la_clave(self):
        with self.assertRaises(ImproperlyConfigured) as e:
            self.leer("psql -h aws-0.pooler.supabase.com -p 5432 -d postgres -U postgres.abc password=Secreta9")
        self.assertIn("comando psql", str(e.exception))
        self.assertNotIn("Secreta9", str(e.exception))
        with self.assertRaises(ImproperlyConfigured) as e:
            self.leer("postgresql://postgres.abc:[YOUR-PASSWORD@db.abc.supabase.co:5432/postgres")
        self.assertIn("corchetes", str(e.exception))
