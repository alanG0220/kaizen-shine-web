"""Responsabilidades y obligaciones desde el portal; tareas al asignar o quitar obligaciones (datos ficticios)."""
from datetime import date
from unittest import mock

from django.test import TestCase

from config import pruebas as P
from tareas.importar import importar_control
from tareas.models import Integrante, Obligacion, Tarea, Vencimiento
from tareas.tests.test_tareas import hojas_de_prueba

HOY = date(2026, 12, 1)


@mock.patch("django.utils.timezone.localdate", lambda *a, **k: HOY)
class CatalogoTest(TestCase):
    def setUp(self):
        self.org = P.org()
        importar_control(self.org, hojas_de_prueba())
        for nombre, usuario in (("Gloria Ruiz", "gloria"), ("Ana Pérez", "ana")):
            i = Integrante.objects.get(nombre=nombre)
            i.usuario = P.usuario(usuario, self.org)
            i.save()
        self.g = P.cliente("gloria")
        self.ret = Obligacion.objects.get(nombre="Retención en la fuente")

    def test_crear_y_desactivar_responsabilidades_y_obligaciones(self):
        r = self.g.post("/api/tareas/tableros/", {"nombre": "Medios magnéticos", "color": "#2c6e91"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        tablero = r.data["id"]
        r = self.g.post("/api/tareas/obligaciones/", {"responsabilidad": tablero, "nombre": "Exógena nacional",
                                                      "calculo": "DIG", "dias_internos": 10}, format="json")
        self.assertEqual((r.status_code, r.data["activa"]), (201, True))
        self.assertIn("nombre", self.g.post("/api/tareas/obligaciones/", {"responsabilidad": tablero, "nombre": "exógena nacional"},
                                            format="json").data)
        lista = self.g.get("/api/tareas/tableros/").data
        self.assertTrue(any(t["nombre"] == "Medios magnéticos" for t in lista["tableros"]))
        # Solo la gerencia
        self.assertEqual(P.cliente("ana").post("/api/tareas/tableros/", {"nombre": "X"}, format="json").status_code, 403)
        # Desactivar la retención cerrando sus tareas abiertas: no se generan más
        abiertas = Tarea.objects.filter(obligacion=self.ret).exclude(estado__in=Tarea.CIERRAN).count()
        r = self.g.patch(f"/api/tareas/obligaciones/{self.ret.id}/", {"activa": False, "cerrar_abiertas": True}, format="json")
        self.assertEqual((r.data["activa"], r.data["tareas_no_aplica"]), (False, abiertas))
        r = self.g.post("/api/tareas/generar/", {"obligacion": self.ret.id, "periodo": "Diciembre 2026"}, format="json")
        self.assertEqual(r.data["creadas"], 0)
        activa = {o["id"]: o["activa"] for t in self.g.get("/api/tareas/resumen/").data["tableros"] for o in t["obligaciones"]}
        self.assertFalse(activa[self.ret.id])

    def test_asignar_crea_tareas_vigentes_y_quitar_las_deja_no_aplica(self):
        beta = Tarea.objects.filter(empresa__nit="900222334").first().empresa
        Vencimiento.objects.create(obligacion=self.ret, periodo="Diciembre 2026", clave="4", fecha=date(2027, 1, 19))
        Vencimiento.objects.create(obligacion=self.ret, periodo="Octubre 2026", clave="4", fecha=date(2026, 11, 17))  # ya pasó
        url = f"/api/tareas/clientes/{beta.id}/"
        # BETA no tiene contrato de retención: quitarla deja su tarea abierta de noviembre en «No aplica»
        r = self.g.patch(url, {"obligaciones": []}, format="json")
        self.assertEqual((r.status_code, r.data["tareas_no_aplica"]), (200, 1))
        nov = Tarea.objects.get(empresa=beta, obligacion=self.ret, periodo="Noviembre 2026")
        self.assertEqual(nov.estado, "NA")
        self.assertIn("No procede", nov.observaciones)
        # Se vuelve a asignar: se crea diciembre (vigente); octubre ya venció y noviembre ya existe
        r = self.g.patch(url, {"obligaciones": [self.ret.id]}, format="json")
        self.assertEqual(r.data["tareas_creadas"], 1)
        dic = Tarea.objects.get(empresa=beta, obligacion=self.ret, periodo="Diciembre 2026")
        self.assertEqual((dic.fecha_limite, dic.estado), (date(2027, 1, 19), "PEN"))
        self.assertFalse(Tarea.objects.filter(empresa=beta, periodo="Octubre 2026").exists())
        # Sin cerrar_quitadas, quitar no toca las tareas
        r = self.g.patch(url, {"obligaciones": [], "cerrar_quitadas": False}, format="json")
        dic.refresh_from_db()
        self.assertEqual((r.data["tareas_no_aplica"], dic.estado), (0, "PEN"))
