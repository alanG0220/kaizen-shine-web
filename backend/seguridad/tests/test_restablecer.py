import os
from io import StringIO
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from seguridad import totp
from seguridad.models import SegundoFactor


class RestablecerTest(TestCase):
    def test_restablece_solo_con_la_variable(self):
        u = User.objects.create_superuser("carlos", "c@x.test", "Clave-larga-2026")
        s, _ = totp.iniciar(u)
        totp.activar(u, totp.hotp(s, totp.paso_actual()))
        salida = StringIO()
        call_command("restablecer_segundo_factor", stdout=salida)
        self.assertTrue(totp.activo(u))
        with mock.patch.dict(os.environ, {"RESTABLECER_SEGUNDO_FACTOR": "carlos"}):
            call_command("restablecer_segundo_factor", stdout=salida)
        self.assertFalse(SegundoFactor.objects.filter(usuario=u).exists())
        self.assertIn("restablecido", salida.getvalue())
