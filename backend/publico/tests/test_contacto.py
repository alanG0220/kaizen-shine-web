from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from publico.models import SolicitudContacto

DATOS = {"nombre": "Ana Pérez", "empresa": "Restaurante X", "correo": "ana@example.com", "telefono": "3001234567",
         "mensaje": "Necesito <b>ayuda</b> con costos", "autoriza": True}


@mock.patch("publico.api.enviar_correo", return_value=True)
class ContactoTest(TestCase):
    def setUp(self):
        cache.clear()
        self.c = APIClient()

    def test_guarda_con_prueba_de_autorizacion_y_envia_dos_correos(self, enviar):
        r = self.c.post("/api/publico/contacto/", DATOS, format="json")
        self.assertEqual(r.status_code, 201)
        s = SolicitudContacto.objects.get()
        self.assertTrue(s.autoriza_datos and s.autorizado_en and s.texto_autorizacion and s.correo_enviado)
        self.assertEqual(enviar.call_count, 2)
        interno = enviar.call_args_list[0]
        self.assertIn("&lt;b&gt;ayuda&lt;/b&gt;", interno.args[2])  # HTML escapado
        self.assertEqual(interno.kwargs["responder_a"], "ana@example.com")

    def test_sin_autorizacion_no_se_guarda(self, enviar):
        r = self.c.post("/api/publico/contacto/", {**DATOS, "autoriza": False}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("autorizar", r.data["error"])
        self.assertFalse(SolicitudContacto.objects.exists())
        enviar.assert_not_called()

    def test_robot_no_se_guarda(self, enviar):
        r = self.c.post("/api/publico/contacto/", {**DATOS, "web": "http://spam"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(SolicitudContacto.objects.exists())

    def test_limite_por_hora(self, enviar):
        for _ in range(5):
            self.c.post("/api/publico/contacto/", DATOS, format="json")
        self.assertEqual(self.c.post("/api/publico/contacto/", DATOS, format="json").status_code, 429)


class CorreoSinLlaveTest(TestCase):
    def test_sin_llave_no_falla(self):
        from config.correo import enviar_correo

        with mock.patch.dict("os.environ", {"RESEND_API_KEY": ""}):
            self.assertFalse(enviar_correo("x@example.com", "Prueba", "<p>hola</p>"))
