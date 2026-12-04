"""PUC comercial común (Decreto 2650): catálogo base, copia por empresa, activar/desactivar y auxiliares."""
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.test import TestCase

from config import pruebas as P
from contabilidad import servicios as S
from contabilidad.models import Clase
from empresas.models import CuentaPUC, CuentaPUCBase, Organizacion
from empresas.puc import ErrorPUC, activar, aplicar, crear_auxiliar


class CatalogoTest(TestCase):
    def test_catalogo_cargado_hasta_subcuenta(self):
        self.assertGreater(CuentaPUCBase.objects.count(), 2400)
        self.assertEqual(set(len(c) for c in CuentaPUCBase.objects.values_list("codigo", flat=True)), {1, 2, 4, 6})
        self.assertEqual(CuentaPUCBase.objects.get(codigo="11").nombre, "Disponible")
        self.assertEqual(CuentaPUCBase.objects.get(codigo="110505").nombre, "Caja general")
        self.assertFalse(CuentaPUCBase.objects.get(codigo="47").activa_por_defecto)  # ajustes por inflación (derogado)
        # todo código tiene su padre en el catálogo
        codigos = set(CuentaPUCBase.objects.values_list("codigo", flat=True))
        self.assertFalse([c for c in codigos if len(c) > 1 and (c[:1] if len(c) == 2 else c[:-2]) not in codigos])


class PucEmpresaTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", programa="KAI")

    def test_aplicar_conserva_lo_propio_y_unifica_nombres(self):
        CuentaPUC.objects.create(empresa=self.e, codigo="110505", nombre="CAJA GENERAL WO")
        CuentaPUC.objects.create(empresa=self.e, codigo="11050501", nombre="Caja sede centro")
        CuentaPUC.objects.create(empresa=self.e, codigo="219522", nombre="Préstamos socio")  # no está en el decreto
        r = aplicar(self.e)
        self.assertEqual(r["renombradas"], 1)
        self.assertEqual(r["no_estandar"], ["219522"])
        caja = CuentaPUC.objects.get(empresa=self.e, codigo="110505")
        self.assertEqual((caja.nombre, caja.movimiento), ("Caja general", False))  # su auxiliar lleva el movimiento
        self.assertTrue(CuentaPUC.objects.get(empresa=self.e, codigo="11050501").movimiento)
        self.assertTrue(CuentaPUC.objects.get(empresa=self.e, codigo="110510").movimiento)
        self.assertFalse(CuentaPUC.objects.get(empresa=self.e, codigo="1105").movimiento)
        self.assertFalse(CuentaPUC.objects.get(empresa=self.e, codigo="470505").activa)
        self.assertEqual(aplicar(self.e)["creadas"], 0)  # idempotente

    def test_auxiliares_y_activacion(self):
        aplicar(self.e)
        aux = crear_auxiliar(self.e, "111005", "Bancolombia ahorros")
        self.assertEqual(aux.codigo, "11100501")
        self.assertEqual(crear_auxiliar(self.e, "111005", "Davivienda", sufijo="07").codigo, "11100507")
        self.assertFalse(CuentaPUC.objects.get(empresa=self.e, codigo="111005").movimiento)
        with self.assertRaises(ErrorPUC):
            crear_auxiliar(self.e, "1110", "Directo a la cuenta")  # 1110 tiene subcuentas
        with self.assertRaises(ErrorPUC):
            crear_auxiliar(self.e, "11100501", "Nivel 10")
        # una subcuenta con movimientos no se parte sin trasladar su saldo
        caja, capital = (CuentaPUC.objects.get(empresa=self.e, codigo=c) for c in ("110505", "310505"))
        S.contabilizar(self.e, date(2027, 1, 2), Clase.MANUAL, [S.Linea(cuenta=caja, debito=D(100)),
                                                                S.Linea(cuenta=capital, credito=D(100))], "Aporte")
        with self.assertRaisesMessage(ErrorPUC, "ya tiene movimientos"):
            crear_auxiliar(self.e, "110505", "Caja menor")
        with self.assertRaisesMessage(ErrorPUC, "tiene saldo"):
            activar(self.e, "1105", False)
        # desactivar alcanza la rama; la cuenta inactiva no recibe comprobantes
        self.assertGreater(activar(self.e, "1120", False), 1)
        ahorros = CuentaPUC.objects.get(empresa=self.e, codigo="112005")
        self.assertFalse(ahorros.activa)
        with self.assertRaisesMessage(S.ErrorContable, "inactiva"):
            S.contabilizar(self.e, date(2027, 1, 3), Clase.MANUAL, [S.Linea(cuenta=ahorros, debito=D(1)),
                                                                    S.Linea(cuenta=capital, credito=D(1))], "x")
        activar(self.e, "112005", True)  # activar una hija activa a sus padres
        self.assertTrue(CuentaPUC.objects.get(empresa=self.e, codigo="1120").activa)

    def test_api(self):
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        c = P.cliente("conta", self.e)
        self.assertFalse(c.get("/api/contabilidad/plan/").data["tiene_puc"])
        r = c.post("/api/contabilidad/plan/aplicar/", {}, format="json")
        self.assertGreater(r.data["creadas"], 2400)
        d = c.get("/api/contabilidad/plan/?q=1105").data
        self.assertTrue(d["tiene_puc"])
        self.assertEqual(d["cuentas"][0]["codigo"], "1105")
        r = c.post("/api/contabilidad/plan/auxiliar/", {"padre": "110505", "nombre": "Caja menor"}, format="json")
        self.assertEqual((r.status_code, r.data["codigo"]), (201, "11050501"))
        r = c.post("/api/contabilidad/plan/activar/", {"codigo": "1115", "activa": False}, format="json")
        self.assertEqual(r.data["cambiadas"], 1 + CuentaPUC.objects.filter(empresa=self.e, codigo__startswith="1115").count() - 1)
        movs = c.get("/api/contabilidad/cuentas/?movimiento=1&q=1115").data["cuentas"]
        self.assertEqual(movs, [])


class EmpresaNuevaTest(TestCase):
    def test_empresa_kaizen_nace_con_el_puc(self):
        User.objects.create_superuser("root", "r@x.test", "Clave-larga-2026")
        op = P.cliente("root")
        org = Organizacion.objects.create(nombre="Firma", slug="firma", max_empresas=3)
        r = op.post("/api/plataforma/empresas/", {"organizacion": org.id, "nit": "900222333", "razon_social": "Nueva SAS",
                                                   "programa_contable": "KAI", "predeterminados": True}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertGreater(CuentaPUC.objects.filter(empresa_id=r.data["id"]).count(), 2400)
        r = op.post("/api/plataforma/empresas/", {"organizacion": org.id, "nit": "900333444", "razon_social": "Siigo SAS",
                                                   "programa_contable": "SIIGO", "predeterminados": False}, format="json")
        self.assertEqual(CuentaPUC.objects.filter(empresa_id=r.data["id"]).count(), 0)
