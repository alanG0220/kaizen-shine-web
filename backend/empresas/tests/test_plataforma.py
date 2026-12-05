from django.contrib.auth.models import User
from django.test import TestCase

from config import pruebas as P
from empresas.models import Acceso, Empresa
from empresas.plataforma import digito_verificacion
from seguridad import totp


class PlataformaTest(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser("root", "r@x.test", "Clave-larga-2026")
        self.op = P.cliente("root")

    def test_digito_de_verificacion(self):
        self.assertEqual(digito_verificacion("901382749"), "4")  # Kaizen BG: 901.382.749-4
        self.assertEqual(digito_verificacion("860034313"), "7")

    def test_operador_crea_organizacion_empresa_y_usuario(self):
        r = self.op.post("/api/plataforma/organizaciones/", {"nombre": "Firma Prueba", "nit": "900000001", "max_empresas": 2,
                                                              "max_usuarios": 3}, format="json")
        org = r.data["id"]
        self.assertTrue(User.objects.get(username="root").perfil.admin_organizacion)  # quedó vinculado
        r = self.op.post("/api/plataforma/empresas/", {"organizacion": org, "nit": "901382749", "dv": "5",
                                                        "razon_social": "Empresa Uno SAS", "programa_contable": "SIIGO"}, format="json")
        self.assertIn("es 4", str(r.data["dv"]))
        r = self.op.post("/api/plataforma/empresas/", {"organizacion": org, "nit": "901382749", "razon_social": "Empresa Uno SAS",
                                                        "programa_contable": "SIIGO", "modulos": ["POS", "NOM"]}, format="json")
        self.assertEqual((r.status_code, r.data["dv"], r.data["modulos"]), (201, "4", ["NOM", "POS"]))
        empresa = r.data["id"]
        r = self.op.post("/api/plataforma/usuarios/", {"organizacion": org, "usuario": "laura", "clave": "123",
                                                        "accesos": [{"empresa": empresa, "rol": "CON"}]}, format="json")
        self.assertIn("clave", r.data)
        r = self.op.post("/api/plataforma/usuarios/", {"organizacion": org, "usuario": "laura", "clave": "Otra-clave-segura-9",
                                                        "nombre": "Laura", "accesos": [{"empresa": empresa, "rol": "CON"}]}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Acceso.objects.get(usuario__username="laura").rol, "CON")
        # La contadora entra y ve su empresa
        self.assertEqual([e["id"] for e in P.cliente("laura").get("/api/yo/").data["empresas"]], [empresa])

    def test_cambiar_modulos_de_una_empresa_existente(self):
        org = P.org("Firma M", "900000021")
        e = P.empresa(org, "900000022")
        r = self.op.patch(f"/api/plataforma/empresas/{e.id}/", {"modulos": ["CONT", "POS", "COST"]}, format="json")
        self.assertEqual((r.status_code, r.data["modulos"]), (200, ["CONT", "COST", "POS"]))
        r = self.op.patch(f"/api/plataforma/empresas/{e.id}/", {"modulos": ["CONT"]}, format="json")
        self.assertEqual(r.data["modulos"], ["CONT"])
        pos = e.modulos.get(modulo="POS")
        self.assertEqual((pos.activo, pos.hasta is not None), (False, True))  # queda en el historial con fecha de fin
        r = self.op.patch(f"/api/plataforma/empresas/{e.id}/", {"modulos": ["CONT", "POS"]}, format="json")
        self.assertEqual((r.data["modulos"], e.modulos.get(modulo="POS").hasta), (["CONT", "POS"], None))
        self.assertEqual(self.op.patch(f"/api/plataforma/empresas/{e.id}/", {"modulos": ["XXX"]}, format="json").status_code, 400)
        # Pasar a contabilidad en Kaizen activa el módulo de contabilidad
        otra = P.empresa(org, "900000023")
        self.op.patch(f"/api/plataforma/empresas/{otra.id}/", {"modulos": []}, format="json")
        r = self.op.patch(f"/api/plataforma/empresas/{otra.id}/", {"programa_contable": "KAI"}, format="json")
        self.assertEqual(r.data["modulos"], ["CONT"])
        # En bloque: agregar POS y COST a las dos, quitar CONT
        r = self.op.post("/api/plataforma/empresas/modulos/", {"empresas": [e.id, otra.id], "agregar": ["POS", "COST"],
                                                               "quitar": ["CONT"]}, format="json")
        self.assertEqual(r.data["empresas"], 2)
        self.assertEqual(sorted(otra.modulos.filter(activo=True).values_list("modulo", flat=True)), ["COST", "POS"])
        self.assertEqual(self.op.post("/api/plataforma/empresas/modulos/", {"empresas": [e.id]}, format="json").status_code, 400)
        # El administrador de la organización no cambia lo contratado
        P.usuario("adm", org, admin_org=True)
        r = P.cliente("adm").patch(f"/api/plataforma/empresas/{e.id}/", {"modulos": ["NOM"]}, format="json")
        self.assertEqual(r.status_code, 403)
        r = P.cliente("adm").post("/api/plataforma/empresas/modulos/", {"empresas": [e.id], "agregar": ["NOM"]}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_admin_de_organizacion_solo_la_suya_y_con_limites(self):
        a = P.org("Firma A", "900000011")
        b = P.org("Firma B", "900000012")
        a.max_empresas = 1
        a.save()
        P.usuario("jefa", a, admin_org=True)
        jefa = P.cliente("jefa")
        self.assertEqual([o["id"] for o in jefa.get("/api/plataforma/").data["organizaciones"]], [a.id])
        self.assertEqual(jefa.post("/api/plataforma/organizaciones/", {"nombre": "X", "nit": "1"}, format="json").status_code, 403)
        self.assertEqual(jefa.post("/api/plataforma/empresas/", {"organizacion": b.id, "nit": "800000001", "razon_social": "Ajena",
                                                                 "programa_contable": "WO"}, format="json").status_code, 404)
        datos = {"organizacion": a.id, "nit": "800000001", "razon_social": "Propia", "programa_contable": "WO", "predeterminados": False}
        self.assertEqual(jefa.post("/api/plataforma/empresas/", datos, format="json").status_code, 201)
        r = jefa.post("/api/plataforma/empresas/", {**datos, "nit": "800000002"}, format="json")
        self.assertIn("permite 1", r.data["error"])
        r = jefa.patch(f"/api/plataforma/organizaciones/{a.id}/", {"max_empresas": 99}, format="json")
        a.refresh_from_db()
        self.assertEqual(a.max_empresas, 1)  # no se sube su propio límite
        P.usuario("aux", a)
        self.assertEqual(P.cliente("aux").get("/api/plataforma/").status_code, 403)


class AdminConSegundoFactorTest(TestCase):
    def formulario(self, **datos):
        from django.test import RequestFactory

        from seguridad.admin_login import LoginAdminConSegundoFactor

        f = LoginAdminConSegundoFactor(RequestFactory().post("/admin/login/"),
                                       data={"username": "root", "password": "Clave-larga-2026", **datos})
        return f.is_valid(), " ".join(f.non_field_errors())

    def test_admin_exige_segundo_factor(self):
        User.objects.create_superuser("root", "r@x.test", "Clave-larga-2026")
        ok, error = self.formulario()
        self.assertFalse(ok)
        self.assertIn("Active primero el segundo factor", error)
        u = User.objects.get(username="root")
        secreto, _ = totp.iniciar(u)
        totp.activar(u, totp.hotp(secreto, totp.paso_actual()))
        ok, error = self.formulario(codigo="000000")
        self.assertFalse(ok)
        self.assertIn("incorrecto", error)
        self.assertTrue(self.formulario(codigo=totp.hotp(secreto, totp.paso_actual() + 1))[0])
