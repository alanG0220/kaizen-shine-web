"""
Retenciones predeterminadas (mejora sobre SIIGO): sin tarifas manuales, cada tarifa con
su propia cuenta bajo la cuenta PUC legal, y auditoría de la parametrización importada.
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from config import pruebas as P
from empresas.impuestos import auditar, crear_predeterminados, impuesto_para
from empresas.models import CuentaPUC, Impuesto, TipoComprobante
from empresas.tipos_documento import CATALOGO, Area, crear_tipos
from terceros.models import Tercero
from tributario.models import Municipio
from tributario.servicios import calcular_retenciones


class RetencionesPredeterminadasTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.emp = P.empresa(self.org, "901000111", "Madrid")
        self.emp.municipios_ica = "11001"
        self.emp.agente_retencion_iva = True
        self.emp.save()

    def test_crea_cada_tarifa_con_su_propia_cuenta_bajo_la_cuenta_legal(self):
        creados = crear_predeterminados(self.emp)
        self.assertTrue(creados)
        ica = Impuesto.objects.filter(empresa=self.emp, tipo="RIC")
        self.assertEqual({i.clave_legal for i in ica}, {"RIC:11001:13.800", "RIC:11001:11.040", "RIC:11001:9.660"})
        cuentas = [i.cuenta.codigo for i in ica]
        self.assertEqual(len(cuentas), len(set(cuentas)), "Una cuenta por tarifa")
        for i in ica:
            self.assertTrue(i.cuenta.codigo.startswith("2368"))
            self.assertEqual(i.cuenta.nombre, i.nombre)
        rica = ica.get(clave_legal="RIC:11001:13.800")
        self.assertEqual(rica.porcentaje, Decimal("1.38"))
        self.assertIn("13,8 por mil", rica.nombre)
        compras = Impuesto.objects.get(empresa=self.emp, clave_legal="RTF:COMPRAS_GENERALES:2.50")
        self.assertTrue(compras.cuenta.codigo.startswith("236540"))
        self.assertTrue(Impuesto.objects.filter(empresa=self.emp, tipo="RIV", cuenta__codigo__startswith="2367").exists())
        # Volver a generar no duplica
        self.assertEqual(crear_predeterminados(self.emp), [])

    def test_respeta_el_perfil_tributario_de_la_empresa(self):
        self.emp.agente_retencion_iva = False
        self.emp.municipios_ica = ""
        self.emp.save()
        crear_predeterminados(self.emp)
        self.assertFalse(Impuesto.objects.filter(empresa=self.emp, tipo__in=["RIV", "RIC"]).exists())
        self.emp.regimen_simple = True
        otra = P.empresa(self.org, "901000222")
        otra.regimen_simple = True
        otra.save()
        self.assertEqual(crear_predeterminados(otra), [])

    def test_no_se_aceptan_tarifas_manuales_ni_cuentas_de_otra_tarifa(self):
        crear_predeterminados(self.emp)
        manual = Impuesto(empresa=self.emp, tipo="RIC", nombre="ReteICA 10", porcentaje=Decimal("1.0"))
        with self.assertRaises(ValidationError) as e:
            manual.full_clean()
        self.assertIn("predeterminadas", str(e.exception))
        # ReteICA 11,04 ‰ usando la cuenta del 13,8 ‰ (el caso encontrado en SIIGO)
        i1104 = Impuesto.objects.get(empresa=self.emp, clave_legal="RIC:11001:11.040")
        i1380 = Impuesto.objects.get(empresa=self.emp, clave_legal="RIC:11001:13.800")
        i1104.cuenta = i1380.cuenta
        with self.assertRaises(ValidationError) as e:
            i1104.full_clean()
        self.assertIn("propia cuenta", str(e.exception))
        # Tarifa cambiada a mano o cuenta fuera de la 2368
        i1104.refresh_from_db()
        i1104.porcentaje = Decimal("1.2")
        with self.assertRaises(ValidationError):
            i1104.full_clean()
        i1104.refresh_from_db()
        i1104.cuenta = CuentaPUC.objects.create(empresa=self.emp, codigo="23659501", nombre="Otras")
        with self.assertRaises(ValidationError) as e:
            i1104.full_clean()
        self.assertIn("2368", str(e.exception))

    def test_el_calculo_lleva_a_la_cuenta_de_su_tarifa(self):
        from tributario.models import TablaTarifas
        from tributario.servicios import validar
        from django.contrib.auth.models import User

        u = User.objects.create_user("contador")
        for t in TablaTarifas.objects.all():
            validar(t, u)
        prov = Tercero.objects.create(nit="900123456", nombre="Restaurante proveedor", responsabilidades="O-48",
                                      declarante=True, ciiu="5611")
        r = calcular_retenciones(self.emp, prov, date(2026, 8, 1), 2000000, iva=380000,
                                 concepto_codigo="SERVICIOS_HOTELES_RESTAURANTES",
                                 municipio=Municipio.objects.get(codigo_dane="11001"))
        for ret in r.retenciones:
            imp = impuesto_para(self.emp, ret.clave)
            self.assertTrue(imp.cuenta.codigo.startswith(ret.cuenta_puc), ret)
        ica = next(x for x in r.retenciones if x.tipo == "ICA")
        self.assertEqual(impuesto_para(self.emp, ica.clave).cuenta.nombre, "ReteICA Bogotá D.C. 13,8 por mil")


class AuditoriaTest(TestCase):
    """Reproduce lo encontrado en una empresa real de SIIGO."""

    def setUp(self):
        self.emp = P.empresa(P.org(), "901000111")

    def cuenta(self, codigo, nombre):
        return CuentaPUC.objects.create(empresa=self.emp, codigo=codigo, nombre=nombre)

    def test_detecta_cuentas_de_otra_tarifa_y_tarifas_manuales(self):
        Impuesto.objects.create(empresa=self.emp, tipo="RIC", nombre="ReteICA 10%", porcentaje=Decimal("1.0"),
                                cuenta=self.cuenta("23680501", "Rete Ica 13.8"))
        Impuesto.objects.create(empresa=self.emp, tipo="IVA", nombre="IVA 0%", porcentaje=Decimal("0"),
                                cuenta=self.cuenta("24080501", "IVA descontable 19%"),
                                cuenta_ventas=self.cuenta("24080101", "IVA generado 19%"))
        Impuesto.objects.create(empresa=self.emp, tipo="IVA", nombre="IVA 19%", porcentaje=Decimal("19"),
                                cuenta=CuentaPUC.objects.get(empresa=self.emp, codigo="24080501"))
        hallazgos = auditar(self.emp)
        textos = " | ".join(f"{h.impuesto}: {h.problema}" for h in hallazgos)
        self.assertIn("ReteICA «ReteICA 10%»", textos)
        self.assertIn("13,8", textos)
        self.assertIn("IVA «IVA 0%»", textos)
        self.assertTrue(any("a mano" in h.problema for h in hallazgos))
        self.assertFalse(any(h.impuesto == "IVA «IVA 19%»" for h in hallazgos), "IVA 19 % en cuenta 19 % está bien")

    def test_empresa_con_predeterminados_queda_limpia(self):
        self.emp.municipios_ica = "11001"
        self.emp.agente_retencion_iva = True
        self.emp.save()
        crear_predeterminados(self.emp)
        self.assertEqual(auditar(self.emp), [])

    def test_api_solo_para_el_equipo_contable(self):
        P.usuario("aux", self.emp.organizacion, accesos=[(self.emp, "AUX")])
        P.usuario("cli", cliente_de=self.emp)
        r = P.cliente("aux", self.emp).get("/api/parametrizacion/auditoria-impuestos/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(P.cliente("cli", self.emp).get("/api/parametrizacion/auditoria-impuestos/").status_code, 403)
        self.assertEqual(P.cliente("cli", self.emp).post("/api/parametrizacion/predeterminados/", {}, format="json").status_code, 403)


class TiposDocumentoTest(TestCase):
    def setUp(self):
        self.emp = P.empresa(P.org(), "901000111")

    def test_catalogo_cubre_las_cuatro_areas_y_codigos_unicos(self):
        areas = {c.area for c in CATALOGO}
        self.assertEqual(areas, {Area.FACTURACION, Area.CONTABILIDAD, Area.NOMINA, Area.COSTOS})
        codigos = [c.codigo for c in CATALOGO]
        self.assertEqual(len(codigos), len(set(codigos)))
        for esperado in ("FV", "FC", "DS", "CE", "RC", "NCV", "NE", "PRD", "TR"):
            self.assertIn(esperado, codigos)
        dian = {c.codigo: c.codigo_dian for c in CATALOGO if c.electronico}
        self.assertEqual(dian["FV"], "01")
        self.assertEqual(dian["DS"], "05")
        self.assertEqual(dian["NE"], "102")

    def test_crear_tipos_por_area_sin_duplicar(self):
        creados = crear_tipos(self.emp, [Area.NOMINA])
        self.assertEqual({t.clase for t in creados}, {"NE", "NAN", "LN", "PSS", "PRV", "LC"})
        todos = crear_tipos(self.emp)
        self.assertEqual(TipoComprobante.objects.filter(empresa=self.emp).count(), len(CATALOGO))
        self.assertNotIn("NE", {t.clase for t in todos})

    def test_api_catalogo_con_lo_configurado(self):
        P.usuario("aux", self.emp.organizacion, accesos=[(self.emp, "AUX")])
        c = P.cliente("aux", self.emp)
        r = c.post("/api/parametrizacion/predeterminados/", {"retenciones": False, "areas": [Area.FACTURACION]}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data["tipos_documento"]), 9)
        datos = c.get("/api/parametrizacion/tipos-documento/").data
        fact = next(a for a in datos if a["area"] == Area.FACTURACION)
        fv = next(t for t in fact["tipos"] if t["codigo"] == "FV")
        self.assertTrue(fv["electronico"])
        self.assertEqual(len(fv["configurados"]), 1)
        nomina = next(a for a in datos if a["area"] == Area.NOMINA)
        self.assertTrue(all(t["configurados"] == [] for t in nomina["tipos"]))


class ModulosTest(TestCase):
    """Venta por módulos: cada cliente solo usa lo que contrató."""

    def setUp(self):
        from empresas.modulos import POS

        self.org = P.org()
        self.solo_pos = P.empresa(self.org, "901000333", "Cafetería solo POS", modulos=[POS])
        P.usuario("aux", self.org, accesos=[(self.solo_pos, "AUX")])
        self.c = P.cliente("aux", self.solo_pos)

    def test_api_rechaza_modulos_no_contratados(self):
        r = self.c.get("/api/documentos/")
        self.assertEqual(r.status_code, 403)
        self.assertIn("Contabilidad", str(r.data))
        self.assertEqual(self.c.get("/api/inventario/catalogo/").status_code, 403)
        self.assertEqual(self.c.get("/api/dian/sincronizar/").status_code, 403)

    def test_al_activar_el_modulo_queda_disponible(self):
        from empresas.modulos import CONTABILIDAD, activar

        activar(self.solo_pos, CONTABILIDAD)
        self.assertEqual(self.c.get("/api/documentos/").status_code, 200)

    def test_modulo_vencido_se_desactiva_solo(self):
        from datetime import timedelta

        from django.utils import timezone

        from empresas.modulos import CONTABILIDAD, activar, activos

        ayer = timezone.localdate() - timedelta(days=1)
        activar(self.solo_pos, CONTABILIDAD, desde=ayer - timedelta(days=30), hasta=ayer)
        self.assertNotIn(CONTABILIDAD, activos(self.solo_pos))
        self.assertEqual(self.c.get("/api/documentos/").status_code, 403)

    def test_solo_crea_documentos_de_lo_contratado_y_yo_informa_modulos(self):
        creados = crear_tipos(self.solo_pos)
        self.assertEqual([t.clase for t in creados], ["POS"])
        yo = self.c.get("/api/yo/").data
        self.assertEqual(yo["empresas"][0]["modulos"], ["POS"])
        self.assertEqual(len(yo["catalogo_modulos"]), 5)
        catalogo = self.c.get("/api/parametrizacion/tipos-documento/").data
        contratados = [t["codigo"] for a in catalogo for t in a["tipos"] if t["contratado"]]
        self.assertEqual(contratados, ["POS"])
