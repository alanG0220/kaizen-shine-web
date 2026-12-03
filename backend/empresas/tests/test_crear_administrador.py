import os
from io import StringIO
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import TestCase


class CrearAdministradorTest(TestCase):
    def correr(self, **entorno):
        salida = StringIO()
        with mock.patch.dict(os.environ, entorno, clear=False):
            call_command("crear_administrador", stdout=salida)
        return salida.getvalue()

    def test_crea_una_vez_y_no_cambia_la_clave(self):
        self.assertIn("no se hace nada", self.correr())
        datos = {"ADMIN_INICIAL_USUARIO": "carlos", "ADMIN_INICIAL_CORREO": "c@x.test", "ADMIN_INICIAL_CLAVE": "Kz-larga-2026-prueba"}
        self.assertIn("creado", self.correr(**datos))
        u = User.objects.get(username="carlos")
        self.assertTrue(u.is_superuser and u.check_password("Kz-larga-2026-prueba"))
        salida = self.correr(**{**datos, "ADMIN_INICIAL_CLAVE": "Otra-clave-distinta-99"})
        self.assertIn("ya existe", salida)
        self.assertTrue(User.objects.get(username="carlos").check_password("Kz-larga-2026-prueba"))

    def test_rechaza_clave_debil_sin_mostrarla(self):
        with self.assertRaises(CommandError) as e:
            self.correr(ADMIN_INICIAL_USUARIO="carlos", ADMIN_INICIAL_CLAVE="123")
        self.assertNotIn("123 ", str(e.exception) + " ")
        self.assertFalse(User.objects.filter(username="carlos").exists())
