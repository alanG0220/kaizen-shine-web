"""Del manual operativo a la rutina mensual y a los recordatorios de entregas del cliente (datos ficticios)."""
from datetime import date
from unittest import mock

from django.test import TestCase

from config import pruebas as P
from tareas import rutina as R
from tareas.models import EntregaCliente, FichaCliente

MANUAL = {
    "procedimientos": [
        {"nombre": "Causación", "pasos": [{"paso": "1", "actividad": "Descargar XML de la DIAN", "responsable": "Auxiliar"},
                                          {"paso": "2", "actividad": "Causar facturas", "responsable": "Auxiliar", "evidencia": "Sistema"}]},
        {"nombre": "Bancos", "pasos": [{"paso": "1", "actividad": "Conciliar", "responsable": "Contador"}]},
    ],
    "documentos": [{"documento": "Facturas físicas", "frecuencia": "Semanal", "medio": "Físico"},
                   {"documento": "Cierres de caja", "frecuencia": "Diario", "medio": "Drive"},
                   {"documento": "Extractos", "frecuencia": "Mensual", "medio": "Correo"},
                   {"documento": "Contratos", "frecuencia": "Ocasional"}],
}


class RutinaTest(TestCase):
    def setUp(self):
        self.org = P.org("Firma Rutina")
        self.e = P.empresa(self.org, "900777888", "Restaurante Ficticio SAS")
        P.usuario("jefe-rutina", self.org, admin_org=True)
        self.c = P.cliente("jefe-rutina", self.e)
        self.f = FichaCliente.objects.create(empresa=self.e, manual=MANUAL, correo_avisos="cliente@ficticio.test")

    def test_ventanas(self):
        self.assertEqual(R.ventana(R.F.SEMANAL, date(2026, 12, 3)), (date(2026, 11, 30), date(2026, 12, 6), date(2026, 12, 8)))
        self.assertEqual(R.ventana(R.F.QUINCENAL, date(2026, 2, 20)), (date(2026, 2, 16), date(2026, 2, 28), date(2026, 3, 3)))
        self.assertEqual(R.ventana(R.F.MENSUAL, date(2026, 11, 9))[2], date(2026, 12, 5))
        self.assertIsNone(R.frecuencia("Ocasional"))

    def test_rutina_del_mes(self):
        url = f"/api/tareas/clientes/{self.e.id}/rutina/?periodo=2026-12"
        d = self.c.get(url).data
        self.assertEqual([p["actividad"] for p in d["pasos"]], ["Descargar XML de la DIAN", "Causar facturas", "Conciliar"])
        self.assertEqual(d["avance"], {"total": 3, "hechos": 0, "porcentaje": 0})
        self.assertEqual(d["documentos_sin_frecuencia"], ["Contratos"])
        r = self.c.patch(f"/api/tareas/rutina/{d['pasos'][0]['id']}/", {"hecho": True}, format="json")
        self.assertTrue(r.data["hecho"])
        # El manual cambia: se quita «Conciliar» y se agrega un paso; lo hecho se conserva
        self.f.manual = {**MANUAL, "procedimientos": [MANUAL["procedimientos"][0] | {"pasos": MANUAL["procedimientos"][0]["pasos"] + [{"actividad": "Revisar retenciones"}]}]}
        self.f.save()
        d = self.c.post(f"/api/tareas/clientes/{self.e.id}/rutina/", {"periodo": "2026-12"}, format="json").data
        self.assertEqual([(p["actividad"], p["hecho"]) for p in d["pasos"]],
                         [("Descargar XML de la DIAN", True), ("Causar facturas", False), ("Revisar retenciones", False)])
        self.assertEqual(d["avance"]["porcentaje"], 33)
        # Otro mes empieza en ceros
        self.assertEqual(self.c.get(f"/api/tareas/clientes/{self.e.id}/rutina/?periodo=2027-01").data["avance"]["hechos"], 0)

    @mock.patch("tareas.rutina.enviar_correo", return_value=True)
    def test_recordatorios(self, enviar):
        hoy = date(2026, 12, 9)  # miércoles: la semana pasada (30/nov–6/dic) ya se esperaba el martes 8
        r = R.recordar(self.org, hoy=hoy)
        self.assertEqual((r["enviados"], r["documentos"]), (1, 3))  # semanal + diaria de la semana pasada + extractos de noviembre
        para, asunto, html, texto = enviar.call_args.args
        self.assertEqual(para, "cliente@ficticio.test")
        self.assertIn("Facturas físicas", html)
        self.assertNotIn("Contratos", html)
        # Al otro día no se repite (espera 3 días)
        self.assertEqual(R.recordar(self.org, hoy=date(2026, 12, 10))["enviados"], 0)
        # Recibido: ya no se recuerda
        EntregaCliente.objects.filter(empresa=self.e).update(recibido=True)
        self.assertEqual(R.recordar(self.org, hoy=date(2026, 12, 13))["enviados"], 0)

    @mock.patch("tareas.rutina.enviar_correo", return_value=True)
    def test_marcar_recibido_y_api(self, enviar):
        d = self.c.get(f"/api/tareas/clientes/{self.e.id}/rutina/").data
        self.assertTrue(d["entregas"])
        x = d["entregas"][0]
        self.assertTrue(self.c.patch(f"/api/tareas/entregas/{x['id']}/", {"recibido": True}, format="json").data["recibido"])
        self.assertEqual(self.c.get("/api/tareas/entregas/recordatorios/").status_code, 200)
