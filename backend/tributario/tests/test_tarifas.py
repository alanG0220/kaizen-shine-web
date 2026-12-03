from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase

from config import pruebas as P
from terceros.models import Tercero
from tributario.models import Municipio, TablaTarifas
from tributario.servicios import SinTablaVigente, calcular_retenciones, nueva_version, tabla_vigente, validar


class TarifasTest(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("contador")
        for t in TablaTarifas.objects.all():  # la carga inicial llega en borrador
            validar(t, self.u)
        self.bog = Municipio.objects.get(codigo_dane="11001")
        self.emp = P.empresa(P.org(), "901000111", "Madrid")
        self.emp.municipios_ica = "11001"
        self.emp.agente_retencion_iva = True
        self.emp.save()
        self.prov = Tercero.objects.create(nit="900123456", nombre="Carnes SAS", responsabilidades="O-48", declarante=True, ciiu="1011")

    def ret(self, tipo, res):
        return next(r for r in res.retenciones if r.tipo == tipo)

    def test_carga_inicial_es_borrador_y_no_se_usa(self):
        TablaTarifas.objects.update(estado="BOR")
        with self.assertRaises(SinTablaVigente):
            tabla_vigente(date(2026, 8, 1))
        self.assertTrue(tabla_vigente(date(2026, 8, 1), solo_validadas=False))

    def test_cada_factura_usa_la_tabla_de_su_fecha(self):
        # Compra de $800.000: supera 10 UVT ($523.740) pero no 27 UVT ($1.414.098)
        mayo_antes = calcular_retenciones(self.emp, self.prov, date(2026, 5, 7), 800000)
        mayo_despues = calcular_retenciones(self.emp, self.prov, date(2026, 5, 20), 800000)
        julio = calcular_retenciones(self.emp, self.prov, date(2026, 7, 15), 800000)
        self.assertEqual(self.ret("RENTA", mayo_antes).valor, Decimal("20000"))
        self.assertFalse(self.ret("RENTA", mayo_despues).aplica)
        self.assertIn("27", self.ret("RENTA", mayo_despues).motivo)
        self.assertEqual(self.ret("RENTA", julio).valor, Decimal("20000"))
        self.assertIn("0572", self.ret("RENTA", julio).norma)

    def test_no_declarante_y_desconocido(self):
        self.prov.declarante = False
        self.assertEqual(self.ret("RENTA", calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 1000000)).valor, Decimal("35000"))
        self.prov.declarante = None
        r = calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 1000000)
        self.assertEqual(self.ret("RENTA", r).valor, Decimal("25000"))
        self.assertTrue(any("declarante" in a for a in r.avisos))

    def test_exclusiones_del_proveedor_y_la_empresa(self):
        for resp, texto in (("O-15", "autorretenedor"), ("O-47", "simple")):
            self.prov.responsabilidades = resp
            self.assertIn(texto, self.ret("RENTA", calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 1000000)).motivo)
        self.prov.responsabilidades = ""
        self.emp.agente_retencion = False
        self.assertFalse(self.ret("RENTA", calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 1000000)).aplica)

    def test_reteiva(self):
        r = calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 1000000, iva=190000)
        self.assertEqual(self.ret("IVA", r).valor, Decimal("28500"))
        self.prov.responsabilidades = "O-13"
        self.assertFalse(self.ret("IVA", calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 1000000, iva=190000)).aplica)
        self.emp.agente_retencion_iva = False
        self.prov.responsabilidades = ""
        self.assertFalse(self.ret("IVA", calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 1000000, iva=190000)).aplica)

    def test_reteica_bogota_por_actividad_y_residual(self):
        self.prov.ciiu = "5611"
        r = calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 2000000, municipio=self.bog)
        self.assertEqual(self.ret("ICA", r).valor, Decimal("27600"))  # 13,8 por mil
        self.prov.ciiu = "1011"
        r = calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 2000000, municipio=self.bog)
        self.assertEqual(self.ret("ICA", r).valor, Decimal("22080"))  # residual comercio 11,04
        self.assertTrue(any("residual" in a for a in r.avisos))
        self.prov.responsabilidades = "O-47"
        self.assertFalse(self.ret("ICA", calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 2000000, municipio=self.bog)).aplica)

    def test_sin_tabla_en_un_municipio_avisa(self):
        med = Municipio.objects.get(codigo_dane="05001")
        self.emp.municipios_ica = "11001,05001"
        r = calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 2000000, municipio=med)
        self.assertTrue(any("Medellín" in a for a in r.avisos))

    def test_nueva_version_y_cierre_automatico_de_la_anterior(self):
        actual = tabla_vigente(date(2026, 12, 1))
        nueva = nueva_version(actual, date(2027, 1, 1), "Retención 2027", "Resolución DIAN UVT 2027", uvt=55000)
        self.assertEqual((nueva.estado, nueva.conceptos.count()), ("BOR", actual.conceptos.count()))
        validar(nueva, self.u)
        actual.refresh_from_db()
        self.assertEqual(actual.vigente_hasta, date(2026, 12, 31))
        self.assertEqual(tabla_vigente(date(2027, 3, 1)).uvt, 55000)
        self.assertEqual(tabla_vigente(date(2026, 12, 31)).uvt, 52374)

    def test_no_se_pueden_cruzar_dos_tablas_validadas(self):
        t = TablaTarifas(nombre="Cruce", alcance="NAL", vigente_desde=date(2026, 6, 1), vigente_hasta=date(2026, 6, 10),
                         norma="x", uvt=52374, estado="VAL")
        with self.assertRaises(ValidationError):
            t.full_clean()


class CondicionEmpresaProveedorTest(TarifasTest):
    def test_empresa_regimen_simple_no_retiene(self):
        self.emp.regimen_simple = True
        r = calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 1000000)
        self.assertFalse(self.ret("RENTA", r).aplica)
        self.assertIn("régimen simple", self.ret("RENTA", r).motivo)

    def test_grandes_contribuyentes_entre_si_sin_reteiva(self):
        self.emp.gran_contribuyente = True
        self.prov.responsabilidades = "O-13"
        r = calcular_retenciones(self.emp, self.prov, date(2026, 8, 1), 1000000, iva=190000)
        self.assertIn("grandes contribuyentes", self.ret("IVA", r).motivo)

    def test_ficha_incompleta_avisa(self):
        incompleto = Tercero.objects.create(nit="800", nombre="Sin datos")
        r = calcular_retenciones(self.emp, incompleto, date(2026, 8, 1), 1000000)
        self.assertTrue(any("CIIU" in a and "responsabilidades" in a for a in r.avisos))
