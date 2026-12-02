from datetime import timedelta

from django.test import TestCase, override_settings

from actividad.models import Evento, SesionTrabajo, TiempoEmpresa
from config import pruebas as P
from documentos.models import Documento


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media")
class ActividadTest(TestCase):
    def setUp(self):
        self.o = P.org()
        self.e1 = P.empresa(self.o, "1", "A")
        self.e2 = P.empresa(self.o, "2", "B")
        self.aux = P.usuario("aux", self.o, accesos=[(self.e1, "AUX"), (self.e2, "AUX")])
        self.aux2 = P.usuario("aux2", self.o, accesos=[(self.e2, "AUX")])
        self.cont = P.usuario("cont", self.o, accesos=[(self.e1, "CON")])
        self.adm = P.usuario("adm", self.o, admin_org=True)
        self.doc = Documento.objects.create(empresa=self.e1, cufe="c1", tiene_xml=True)

    def test_login_abre_sesion_y_registra_evento(self):
        c = P.cliente("aux")
        self.assertIn("sesion", c.login_data)
        self.assertEqual(SesionTrabajo.objects.filter(usuario=self.aux, fin__isnull=True).count(), 1)
        self.assertTrue(Evento.objects.filter(usuario=self.aux, accion="entrar").exists())

    def test_nuevo_login_cierra_sesion_anterior(self):
        P.cliente("aux")
        P.cliente("aux")
        self.assertEqual(SesionTrabajo.objects.filter(usuario=self.aux, fin__isnull=True).count(), 1)
        self.assertEqual(SesionTrabajo.objects.get(usuario=self.aux, fin__isnull=False).motivo_fin, "nueva_sesion")

    def test_latidos_separan_conectado_de_activo_y_reparten_por_empresa(self):
        s = SesionTrabajo.objects.create(usuario=self.aux)
        t = s.ultimo_latido
        s.latido(True, t + timedelta(seconds=60), empresa=self.e1)
        s.latido(False, t + timedelta(seconds=120), empresa=self.e1)
        s.latido(True, t + timedelta(seconds=180), empresa=self.e2)
        self.assertEqual((s.segundos_conectado, s.segundos_activo), (180, 120))
        t1 = TiempoEmpresa.objects.get(sesion=s, empresa=self.e1)
        t2 = TiempoEmpresa.objects.get(sesion=s, empresa=self.e2)
        self.assertEqual((t1.segundos_conectado, t1.segundos_activo, t2.segundos_activo), (120, 60, 60))

    def test_latido_no_suma_horas_si_el_equipo_se_suspende(self):
        s = SesionTrabajo.objects.create(usuario=self.aux)
        self.assertFalse(s.latido(True, s.ultimo_latido + timedelta(hours=2)))
        s.refresh_from_db()
        self.assertEqual(s.motivo_fin, "inactividad")
        self.assertEqual(s.segundos_conectado, 0)

    def test_evento_ver_documento_y_reporte(self):
        c = P.cliente("aux", self.e1)
        s = SesionTrabajo.objects.get(usuario=self.aux, fin__isnull=True)
        s.segundos_conectado, s.segundos_activo = 3600, 1800
        s.save()
        self.assertEqual(c.post("/api/actividad/evento/", {"accion": "ver", "documento": self.doc.id, "duracion_seg": 80}).status_code, 200)
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {c.login_data['access']}")  # sin empresa: reporte total
        fila = c.get("/api/actividad/productividad/").data["usuarios"][0]
        self.assertEqual(fila["usuario"], "aux")
        self.assertEqual((fila["horas_conectado"], fila["horas_activo"], fila["porcentaje_activo"]), (1.0, 0.5, 50.0))
        self.assertEqual((fila["documentos_trabajados"], fila["documentos_por_hora_activa"]), (1, 2.0))
        self.assertEqual(fila["seg_promedio_por_documento"], 80)
        self.assertTrue(fila["cumple_meta"])

    def test_reporte_por_empresa_usa_solo_el_tiempo_en_esa_empresa(self):
        P.cliente("aux")
        s = SesionTrabajo.objects.get(usuario=self.aux, fin__isnull=True)
        s.segundos_conectado = 7200
        s.save()
        TiempoEmpresa.objects.create(sesion=s, empresa=self.e1, segundos_conectado=1800, segundos_activo=900)
        TiempoEmpresa.objects.create(sesion=s, empresa=self.e2, segundos_conectado=5400, segundos_activo=5000)
        fila = P.cliente("adm", self.e1).get("/api/actividad/productividad/").data["usuarios"]
        fila = next(f for f in fila if f["usuario"] == "aux")
        self.assertEqual((fila["horas_conectado"], fila["horas_activo"]), (0.5, 0.25))

    def test_no_registra_documento_de_otra_empresa(self):
        c = P.cliente("aux2", self.e2)
        r = c.post("/api/actividad/evento/", {"accion": "ver", "documento": self.doc.id, "duracion_seg": 10})
        self.assertEqual(r.status_code, 404)

    def test_alcance_del_reporte(self):
        otra = P.org("Otra firma", "900000002")
        P.usuario("ajeno", otra)
        for u in ("aux", "aux2", "cont", "ajeno"):
            P.cliente(u)
        ver = lambda u: sorted(f["usuario"] for f in P.cliente(u).get("/api/actividad/productividad/").data["usuarios"])
        self.assertEqual(ver("aux"), ["aux"])                               # auxiliar: solo él
        self.assertEqual(ver("cont"), ["aux", "cont"])                      # contador: usuarios de sus empresas
        self.assertEqual(ver("adm"), ["adm", "aux", "aux2", "cont"])        # admin de organización: su organización
        P.usuario("kaizen", plataforma=True)
        self.assertIn("ajeno", ver("kaizen"))                               # plataforma Kaizen: todos

    def test_salir_cierra_sesion(self):
        c = P.cliente("aux")
        c.post("/api/auth/salir/")
        self.assertFalse(SesionTrabajo.objects.filter(usuario=self.aux, fin__isnull=True).exists())
