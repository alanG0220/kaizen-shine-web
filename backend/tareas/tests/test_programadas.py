"""Correos diarios disparados por GitHub Actions con la clave de tareas programadas (datos ficticios)."""
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from config import pruebas as P
from tareas.models import FichaCliente, Obligacion, Responsabilidad, Tarea

URL = "/api/interno/correos-diarios/"


class CorreosDiariosTest(TestCase):
    def setUp(self):
        org = P.org("Firma Programada")
        e = P.empresa(org, "900989898", "Diaria Ficticia SAS")
        FichaCliente.objects.create(empresa=e, correo_avisos="diaria@ficticia.test",
                                    manual={"documentos": [{"documento": "Extractos", "frecuencia": "Mensual"}]})
        ob = Obligacion.objects.create(responsabilidad=Responsabilidad.objects.create(organizacion=org, nombre="Trib"), nombre="IVA")
        Tarea.objects.create(organizacion=org, empresa=e, obligacion=ob, periodo="Nov", fecha_limite=timezone.localdate() + timedelta(days=3))

    def test_sin_clave_configurada_no_existe(self):
        with mock.patch.dict("os.environ", {"TAREAS_TOKEN": "", "RESPALDO_TOKEN": ""}):
            self.assertEqual(self.client.post(URL).status_code, 404)

    @mock.patch("tareas.rutina.enviar_correo", return_value=True)
    @mock.patch("tareas.avisos.enviar_correo", return_value=True)
    def test_con_la_clave_del_respaldo(self, avisos, recordatorios):
        with mock.patch.dict("os.environ", {"TAREAS_TOKEN": "", "RESPALDO_TOKEN": "clave-ficticia-larga"}):
            self.assertEqual(self.client.post(URL, HTTP_X_TAREA_TOKEN="otra").status_code, 403)
            r = self.client.post(URL, HTTP_X_TAREA_TOKEN="clave-ficticia-larga")
        self.assertEqual((r.status_code, r.data["avisos"], r.data["obligaciones"]), (200, 1, 1))
        self.assertEqual(avisos.call_args.args[0], "diaria@ficticia.test")
