"""Tablas de tarifas desde el portal: ver, editar en borrador, validar y nueva versión (solo Kaizen las cambia)."""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase

from config import pruebas as P
from tributario.models import TablaTarifas


class TablasApiTest(TestCase):
    def setUp(self):
        User.objects.create_superuser("root", "r@x.test", "Clave-larga-2026")
        self.op = P.cliente("root")
        self.t = TablaTarifas.objects.get(nombre__contains="restablecido")

    def test_ver_editar_validar_y_nueva_version(self):
        lista = self.op.get("/api/tributario/tablas/").data
        self.assertTrue(lista["edita"])
        d = self.op.get(f"/api/tributario/tablas/{self.t.id}/").data
        self.assertTrue(d["conceptos"] and d["impuestos"])
        c = d["conceptos"][0]
        r = self.op.patch(f"/api/tributario/tablas/{self.t.id}/concepto/{c['id']}/", {"tarifa_declarante": "2.5"}, format="json")
        self.assertEqual(r.status_code, 200)
        r = self.op.post(f"/api/tributario/tablas/{self.t.id}/impuesto/", {"impuesto": "IVA", "tarifa": "10", "nombre": "Ficticia"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.op.delete(f"/api/tributario/tablas/{self.t.id}/impuesto/{r.data['id']}/").status_code, 204)
        r = self.op.post(f"/api/tributario/tablas/{self.t.id}/validar/")
        self.assertEqual((r.status_code, r.data["estado"]), (200, "VAL"), r.data)
        # Validada: no se edita; se crea una nueva versión
        r = self.op.patch(f"/api/tributario/tablas/{self.t.id}/concepto/{c['id']}/", {"tarifa_declarante": "3"}, format="json")
        self.assertIn("nueva versión", r.data["error"])
        r = self.op.post(f"/api/tributario/tablas/{self.t.id}/nueva-version/", {"vigente_desde": "2027-01-01",
                                                                               "norma": "Resolución UVT 2027 ficticia", "uvt": 55000}, format="json")
        self.assertEqual((r.status_code, r.data["estado"], Decimal(r.data["uvt"])), (201, "BOR", Decimal(55000)))
        self.assertEqual(len(r.data["impuestos"]), 6)

    def test_permisos(self):
        org = P.org()
        e = P.empresa(org, "900765432")
        P.usuario("con", org, accesos=[(e, "CON")])
        P.usuario("aux", org, accesos=[(e, "AUX")])
        con = P.cliente("con", e)
        self.assertFalse(con.get("/api/tributario/tablas/").data["edita"])
        self.assertEqual(con.post(f"/api/tributario/tablas/{self.t.id}/validar/").status_code, 403)
        self.assertEqual(P.cliente("aux", e).get("/api/tributario/tablas/").status_code, 403)
