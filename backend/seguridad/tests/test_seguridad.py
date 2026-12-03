import base64
import json
from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from config import pruebas as P
from empresas.models import CuentaPUC, Empresa, FormaPago
from seguridad import respaldo, totp
from seguridad.models import SegundoFactor


class TotpTest(TestCase):
    def test_vector_del_rfc_6238(self):
        secreto = base64.b32encode(b"12345678901234567890").decode()
        self.assertEqual(totp.hotp(secreto, totp.paso_actual(59), 8), "94287082")
        self.assertEqual(totp.hotp(secreto, totp.paso_actual(1111111109), 8), "07081804")

    def test_secreto_cifrado(self):
        c = totp.cifrar("JBSWY3DPEHPK3PXP")
        self.assertNotIn("JBSWY3DPEHPK3PXP", c)
        self.assertEqual(totp.descifrar(c), "JBSWY3DPEHPK3PXP")


def codigo(usuario, ahora):
    s = totp.descifrar(SegundoFactor.objects.get(usuario=usuario).secreto_cifrado)
    return totp.hotp(s, totp.paso_actual(ahora))


class LoginDosPasosTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.u = P.usuario("ana", self.org)
        self.c = APIClient()
        self.ahora = 1_800_000_000

    def login(self, usuario="ana"):
        return self.c.post("/api/auth/login/", {"username": usuario, "password": P.CLAVE}, format="json").data

    def activar(self):
        totp.iniciar(self.u)
        return totp.activar(self.u, codigo(self.u, self.ahora), self.ahora)

    def test_sin_segundo_factor_entra_directo(self):
        self.assertIn("access", self.login())

    def test_con_segundo_factor(self):
        respaldos = self.activar()
        self.assertEqual(len(respaldos), 8)
        r = self.login()
        self.assertNotIn("access", r)  # la contraseña sola ya no da acceso
        self.assertEqual(r["segundo_factor"], "verificar")
        with mock.patch("seguridad.totp.paso_actual", return_value=totp.paso_actual(self.ahora + 30)):
            buena = totp.hotp(totp.descifrar(SegundoFactor.objects.get(usuario=self.u).secreto_cifrado),
                              totp.paso_actual(self.ahora + 30))
            self.assertEqual(self.c.post("/api/auth/2fa/verificar/", {"desafio": r["desafio"], "codigo": "000000"},
                                         format="json").status_code, 400)
            ok = self.c.post("/api/auth/2fa/verificar/", {"desafio": r["desafio"], "codigo": buena}, format="json").data
            self.assertIn("access", ok)
            otra = self.c.post("/api/auth/2fa/verificar/", {"desafio": r["desafio"], "codigo": buena}, format="json")
            self.assertIn("incorrecto", otra.data["error"])  # el mismo código no se reutiliza
        ok = self.c.post("/api/auth/2fa/verificar/", {"desafio": r["desafio"], "codigo": respaldos[0]}, format="json").data
        self.assertIn("le quedan 7", ok["aviso"])
        r2 = self.c.post("/api/auth/2fa/verificar/", {"desafio": r["desafio"], "codigo": respaldos[0]}, format="json")
        self.assertEqual(r2.status_code, 400)  # el de respaldo es de un solo uso

    def test_bloqueo_por_intentos(self):
        self.activar()
        for _ in range(totp.MAX_FALLIDOS):
            with self.assertRaises(totp.ErrorSegundoFactor):
                totp.verificar(self.u, "123456")
        with self.assertRaisesMessage(totp.ErrorSegundoFactor, "Demasiados intentos"):
            totp.verificar(self.u, codigo(self.u, self.ahora + 60), self.ahora + 60)
        SegundoFactor.objects.filter(usuario=self.u).update(bloqueado_hasta=timezone.now() - timedelta(seconds=1))
        self.assertEqual(totp.verificar(self.u, codigo(self.u, self.ahora + 60), self.ahora + 60), "app")

    def test_desafio_vencido_o_de_otro_proposito(self):
        d = totp.desafio(self.u, "configurar")
        with self.assertRaises(totp.ErrorSegundoFactor):
            totp.leer_desafio(d, "verificar")
        with mock.patch("django.core.signing.time.time", return_value=__import__("time").time() + 400):
            with self.assertRaisesMessage(totp.ErrorSegundoFactor, "5 minutos"):
                totp.leer_desafio(d, "configurar")

    def test_organizacion_que_lo_exige(self):
        self.org.exigir_segundo_factor = True
        self.org.save()
        r = self.login()
        self.assertEqual((r["segundo_factor"], "access" in r), ("configurar", False))
        datos = self.c.post("/api/auth/2fa/iniciar/", {"desafio": r["desafio"]}, format="json").data
        self.assertTrue(datos["uri"].startswith("otpauth://totp/Kaizen:ana?secret="))
        cod = totp.hotp(datos["secreto"], totp.paso_actual())
        act = self.c.post("/api/auth/2fa/activar/", {"desafio": r["desafio"], "codigo": cod}, format="json").data
        self.assertEqual(len(act["codigos_respaldo"]), 8)
        self.assertIn("access", act)  # queda activo y entra
        with self.assertRaisesMessage(totp.ErrorSegundoFactor, "exige"):
            totp.desactivar(self.u, "000000")
        self.assertEqual(self.login()["segundo_factor"], "verificar")

    def test_plataforma_siempre_y_estado(self):
        P.usuario("root", plataforma=True)
        self.assertEqual(self.login("root")["segundo_factor"], "configurar")
        c = P.cliente("ana")
        self.assertEqual(c.get("/api/auth/2fa/").data["activo"], False)
        self.activar()
        self.assertEqual(c.get("/api/auth/2fa/").data["codigos_respaldo"], 8)
        r = c.post("/api/auth/2fa/desactivar/", {"codigo": codigo(self.u, self.ahora + 90)}, format="json")
        self.assertEqual(r.status_code, 400)  # con el reloj real el código de prueba no sirve
        with mock.patch("seguridad.totp.paso_actual", return_value=totp.paso_actual(self.ahora + 90)):
            r = c.post("/api/auth/2fa/desactivar/", {"codigo": codigo(self.u, self.ahora + 90)}, format="json")
        self.assertFalse(r.data["activo"])


class RespaldoTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.emp = P.empresa(self.org, "901000111", "Cacao Básico")
        self.otra = P.empresa(self.org, "901000222", "Otra")
        caja = CuentaPUC.objects.create(empresa=self.emp, codigo="11050501", nombre="Caja")
        FormaPago.objects.create(empresa=self.emp, nombre="Efectivo", cuenta=caja, es_credito=False)
        CuentaPUC.objects.create(empresa=self.otra, codigo="11050501", nombre="Caja de otra")

    def test_exporta_solo_su_empresa_y_restaura(self):
        datos = json.loads(json.dumps(respaldo.exportar(self.emp), default=str))
        modelos = [o["model"] for o in datos["objetos"]]
        self.assertEqual(modelos[0], "empresas.empresa")
        self.assertEqual(datos["conteo"]["empresas.CuentaPUC"], 1)
        self.assertNotIn("Caja de otra", json.dumps(datos))
        self.assertEqual(respaldo.verificar(datos), [])
        with self.assertRaisesMessage(ValueError, "ya existe"):
            respaldo.restaurar(datos)
        total = len(datos["objetos"])
        FormaPago.objects.filter(empresa=self.emp).delete()  # protegida: se borra primero (simula la pérdida)
        self.emp.delete()
        self.assertFalse(CuentaPUC.objects.filter(nombre="Caja").exists())
        self.assertEqual(respaldo.restaurar(datos), total)
        e = Empresa.objects.get(nit="901000111")
        self.assertEqual((e.cuentas.get().nombre, e.formas_pago.get().cuenta.nombre), ("Caja", "Caja"))
        self.assertEqual(e.modulos.count(), self.otra.modulos.count())

    def test_detecta_referencias_faltantes(self):
        datos = json.loads(json.dumps(respaldo.exportar(self.emp), default=str))
        for o in datos["objetos"]:
            if o["model"] == "empresas.empresa":
                o["fields"]["organizacion"] = 999
        self.assertIn("Organizacion #999", respaldo.verificar(datos)[0])
        self.assertEqual(respaldo.verificar({"formato": "otro"}), ["El archivo no es un respaldo de Kaizen."])

    def test_descarga_solo_administrador(self):
        P.usuario("aux", self.org, accesos=[(self.emp, "AUX")])
        self.assertEqual(P.cliente("aux", self.emp).get("/api/seguridad/respaldo/").status_code, 403)
        P.usuario("jefe", self.org, admin_org=True)
        r = P.cliente("jefe", self.emp).get("/api/seguridad/respaldo/")
        self.assertEqual(r.status_code, 200)
        self.assertIn('filename="respaldo-901000111-', r["Content-Disposition"])
        self.assertEqual(json.loads(r.content)["empresa"]["nit"], "901000111")
