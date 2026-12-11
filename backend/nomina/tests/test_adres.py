"""Lectura del resultado de ADRES pegado por la persona (datos ficticios)."""
from django.test import TestCase

from config import pruebas as P
from nomina import adres

RESULTADO = """ADMINISTRADORA DE LOS RECURSOS DEL SISTEMA GENERAL
Resultados de la consulta

Información Básica del Afiliado :

COLUMNAS\tDATOS
TIPO DE IDENTIFICACIÓN\tCC
NÚMERO DE IDENTIFICACION\t1020304050
NOMBRES\tLAURA PATRICIA
APELLIDOS\tGÓMEZ RUIZ
FECHA DE NACIMIENTO\t**/**/**
DEPARTAMENTO\tBOGOTA D.C.

Datos de afiliación :

ESTADO\tENTIDAD\tREGIMEN\tFECHA DE AFILIACIÓN EFECTIVA\tFECHA DE FINALIZACIÓN DE AFILIACIÓN\tTIPO DE AFILIADO
RETIRADO\tEPS FICTICIA UNO S.A.\tSUBSIDIADO\t01/02/2010\t31/12/2015\tCABEZA DE FAMILIA
ACTIVO\tEPS FICTICIA DOS S.A.S.\tCONTRIBUTIVO\t01/01/2016\t31/12/2999\tCOTIZANTE
"""


class AdresTest(TestCase):
    def test_lee_nombre_y_eps_vigente(self):
        r = adres.leer(RESULTADO, "1020304050")
        self.assertEqual((r["documento"], r["tipo_documento"], r["nombres"], r["apellidos"]),
                         ("1020304050", "13", "Laura Patricia", "Gómez Ruiz"))
        self.assertEqual((r["eps"], r["estado"], r["regimen"], r["tipo_afiliado"]),
                         ("EPS FICTICIA DOS S.A.S.", "ACTIVO", "CONTRIBUTIVO", "COTIZANTE"))
        self.assertEqual(r["avisos"], [])

    def test_avisos(self):
        self.assertIn("1020304050", adres.leer(RESULTADO, "99999")["avisos"][0])  # cédula distinta
        self.assertIn("no parece", adres.leer("hola", "")["avisos"][0])
        r = adres.leer("Resultados de la consulta\nEl afiliado con número de documento 1 no se encuentra en BDUA", "")
        self.assertIn("no está en la BDUA", r["avisos"][0])

    def test_api(self):
        org = P.org()
        e = P.empresa(org, "900123123", modulos=["NOM"])
        P.usuario("aux", org, accesos=[(e, "AUX")])
        c = P.cliente("aux", e)
        r = c.post("/api/nomina/empleados/leer-adres/", {"texto": RESULTADO}, format="json")
        self.assertEqual((r.status_code, r.data["eps"]), (200, "EPS FICTICIA DOS S.A.S."))
        P.usuario("con", org, accesos=[(e, "CON")])
        r = P.cliente("con", e).put("/api/nomina/configuracion/", {"arl": "ARL Ficticia", "caja": "Caja Ficticia"}, format="json")
        self.assertEqual((r.data["config"]["arl"], r.data["config"]["caja"]), ("ARL Ficticia", "Caja Ficticia"))


class ImportarEmpleadosTest(TestCase):
    def setUp(self):
        org = P.org()
        self.e = P.empresa(org, "900123124", modulos=["NOM"])
        self.e.sedes.create(nombre="Sede Norte", centro_costo="02")
        P.usuario("con", org, accesos=[(self.e, "CON")])
        self.c = P.cliente("con", self.e)

    def archivo(self, *filas):
        import io

        import openpyxl

        from nomina import importar as I

        wb = openpyxl.load_workbook(io.BytesIO(I.plantilla()))
        for f in filas:
            wb.active.append(f)
        b = io.BytesIO()
        wb.save(b)
        b.seek(0)
        b.name = "empleados.xlsx"
        return b

    def test_vista_previa_registro_y_errores(self):
        from nomina.models import Empleado

        fila = ["Laura Patricia", "Gómez Ruiz", "CC", "1020304050", "Auxiliar", "laura@ejemplo.co", "Fijo", "01/02/2026", "",
                "1.750.905", "No", 2, "Ventas", "02", "EPS Ficticia", "Fondo Ficticio", "Fondo Ficticio", "", "No", "Sí", 0, 0, 0]
        mala = ["Pedro", "Pérez", "XX", "123", "", "", "", "01/02/2026", "", 1800000]
        r = self.c.post("/api/nomina/empleados/importar/", {"archivo": self.archivo(fila, mala)}, format="multipart")
        self.assertEqual((len(r.data["nuevos"]), len(r.data["errores"])), (1, 1))
        self.assertIn("tipo de documento", r.data["errores"][0])
        r = self.c.post("/api/nomina/empleados/importar/", {"archivo": self.archivo(fila, mala), "registrar": "1"}, format="multipart")
        self.assertEqual(Empleado.objects.filter(empresa=self.e).count(), 0)  # todo o nada
        r = self.c.post("/api/nomina/empleados/importar/", {"archivo": self.archivo(fila), "registrar": "1"}, format="multipart")
        x = Empleado.objects.get(empresa=self.e, documento="1020304050")
        self.assertEqual((x.contrato, x.salario, x.clase_riesgo, x.area, x.sede.centro_costo, x.dependientes),
                         ("FIJ", 1750905, "2", "VEN", "02", True))
        r = self.c.post("/api/nomina/empleados/importar/", {"archivo": self.archivo(fila), "registrar": "1"}, format="multipart")
        self.assertEqual((r.data["sin_cambios"], r.data["nuevos"]), (1, []))  # no duplica
        self.assertEqual(self.c.get("/api/nomina/empleados/importar/").status_code, 200)  # plantilla
