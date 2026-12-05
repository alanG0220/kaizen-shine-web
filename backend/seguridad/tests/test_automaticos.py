"""Respaldos nocturnos: cifrados, uno por empresa y día, con poda y descarga por el administrador (datos ficticios)."""
import json
import shutil
import tempfile
from datetime import date, timedelta
from unittest import mock

from django.core.files.storage import default_storage
from django.test import TestCase, override_settings

from config import pruebas as P
from seguridad import automaticos as A

TMP = tempfile.mkdtemp()


@override_settings(STORAGES={"default": {"BACKEND": "django.core.files.storage.FileSystemStorage",
                                         "OPTIONS": {"location": TMP}},
                             "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}})
class RespaldosNocturnosTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "901000333", "Empresa Ficticia")
        self.inactiva = P.empresa(self.org, "901000444", "Inactiva")
        self.inactiva.activa = False
        self.inactiva.save()

    def test_guarda_cifrado_y_se_restaura_el_json(self):
        r = A.respaldar_todas(date(2027, 3, 10))
        self.assertEqual(([x["empresa"] for x in r["respaldos"]], r["errores"]), (["Empresa Ficticia"], []))
        ruta = r["respaldos"][0]["archivo"]
        with default_storage.open(ruta, "rb") as f:
            crudo = f.read()
        self.assertNotIn(b"901000333", crudo)  # cifrado
        datos = json.loads(A.abrir(self.e, "2027-03-10.kzr"))
        self.assertEqual(datos["empresa"]["nit"], "901000333")
        self.assertEqual(A.listar(self.inactiva), [])
        with self.assertRaises(FileNotFoundError):
            A.abrir(self.e, "../otra/2027-03-10.kzr")

    def test_conserva_30_dias_y_el_primero_de_cada_mes(self):
        hoy = date(2027, 3, 10)
        nombres = [f"{hoy - timedelta(days=d):%Y-%m-%d}.kzr" for d in range(0, 500)]
        quedan = A.conservar(nombres, hoy)
        self.assertIn("2027-02-09.kzr", quedan)       # dentro de los 30 días
        self.assertNotIn("2027-02-08.kzr", quedan)
        self.assertIn("2026-11-01.kzr", quedan)        # primero del mes
        self.assertNotIn("2026-11-02.kzr", quedan)
        self.assertNotIn("2025-12-01.kzr", quedan)     # más de un año
        self.assertLess(len(quedan), 45)

    def test_endpoint_nocturno_y_descarga(self):
        self.assertEqual(self.client.post("/api/interno/respaldos/").status_code, 404)  # sin token configurado
        with mock.patch.dict("os.environ", {"RESPALDO_TOKEN": "token-de-prueba-largo"}):
            self.assertEqual(self.client.post("/api/interno/respaldos/", HTTP_X_RESPALDO_TOKEN="otro").status_code, 403)
            r = self.client.post("/api/interno/respaldos/", HTTP_X_RESPALDO_TOKEN="token-de-prueba-largo")
            self.assertEqual((r.status_code, r.json()["empresas"]), (200, 1))
        P.usuario("jefe", self.org, admin_org=True)
        P.usuario("aux", self.org, accesos=[(self.e, "AUX")])
        jefe = P.cliente("jefe", self.e)
        lista = jefe.get("/api/seguridad/respaldos/").data["respaldos"]
        self.assertEqual(len(lista), 1)
        r = jefe.get(f"/api/seguridad/respaldos/{lista[0]['nombre']}/")
        self.assertEqual((r.status_code, json.loads(r.content)["empresa"]["nit"]), (200, "901000333"))
        self.assertEqual(P.cliente("aux", self.e).get("/api/seguridad/respaldos/").status_code, 403)
        self.assertEqual(jefe.get("/api/seguridad/respaldos/2020-01-01.kzr/").status_code, 404)
