"""CRM de Kaizen BG (datos ficticios)."""
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from config import pruebas as P
from crm.models import Actividad, Prospecto


class CrmTest(TestCase):
    def setUp(self):
        User.objects.create_superuser("root", "r@x.test", "Clave-larga-2026")
        self.c = P.cliente("root")
        self.url = "/api/crm/prospectos/"

    def test_embudo_completo(self):
        r = self.c.post(self.url, {"nombre": "Restaurante Ficticio", "nit": "900765432-1", "origen": "FB", "modulos": ["POS", "CONT"],
                                   "valor_mensual": "250000", "sistema_actual": "Intuipos",
                                   "fecha_proxima": str(timezone.localdate() - timedelta(days=1))}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        pid = r.data["id"]
        self.assertTrue(r.data["vencido"])
        self.assertEqual(r.data["responsable_nombre"], "root")
        self.assertEqual(self.c.post(self.url, {"nombre": "X", "modulos": ["ZZZ"]}, format="json").status_code, 400)
        r = self.c.post(f"{self.url}{pid}/actividad/", {"tipo": "LLA", "texto": "Llamada: quiere demo el martes",
                                                        "proxima_accion": "Demo POS", "fecha_proxima": str(timezone.localdate() + timedelta(days=3))}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.c.patch(f"{self.url}{pid}/", {"etapa": "DEM"}, format="json")
        org = P.org()
        P.empresa(org, "900765432")
        r = self.c.patch(f"{self.url}{pid}/", {"etapa": "GAN"}, format="json").data
        self.assertEqual((r["etapa"], r["empresa_nombre"] != "", r["cerrado"] is not None), ("GAN", True, True))
        self.assertEqual(Actividad.objects.filter(prospecto_id=pid, tipo="ETA").count(), 2)
        res = self.c.get("/api/crm/resumen/").data
        self.assertEqual((res["conversion"], res["vencidos"]), (100.0, 0))
        self.assertEqual(res["origenes"][0]["ganados"], 1)
        self.assertIn("Contabilidad", {m["modulo"] for m in res["modulos_ganados"]})

    def test_perdido_exige_motivo_y_solo_kaizen(self):
        p = Prospecto.objects.create(nombre="Tienda Ficticia")
        r = self.c.patch(f"{self.url}{p.id}/", {"etapa": "PER"}, format="json")
        self.assertIn("motivo_perdida", r.data)
        r = self.c.patch(f"{self.url}{p.id}/", {"etapa": "PER", "motivo_perdida": "Precio"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.c.get("/api/crm/resumen/").data["motivos_perdida"][0]["motivo_perdida"], "Precio")
        org = P.org()
        e = P.empresa(org, "900111000")
        P.usuario("adm", org, accesos=[(e, "CON")], admin_org=True)
        self.assertEqual(P.cliente("adm", e).get(self.url).status_code, 403)
