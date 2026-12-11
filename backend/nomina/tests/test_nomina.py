"""Pruebas de nómina con datos ficticios. Los valores esperados están calculados a mano."""
from datetime import date
from decimal import Decimal

from django.test import TestCase

from config import pruebas as P
from empresas.models import CuentaPUC
from nomina import liquidar as L
from nomina import reglas as R
from nomina.models import CUENTA_SUGERIDA, Empleado, Liquidacion, Novedad, Periodo

D = Decimal


def empleado(empresa, documento="1000000001", salario=2000000, **kw):
    datos = dict(nombres="Laura", apellidos="Prueba", fecha_ingreso=date(2026, 1, 1), salario=salario)
    datos.update(kw)
    return Empleado.objects.create(empresa=empresa, documento=documento, **datos)


def lineas(liq):
    return {l.descripcion: l.valor for l in liq.lineas.all()}


class ReglasTest(TestCase):
    def test_jornada_y_recargos_por_fecha(self):
        self.assertEqual((R.horas_mes(date(2026, 7, 14)), R.horas_mes(date(2026, 7, 15))), (220, 210))
        self.assertEqual(R.recargo_dominical(date(2026, 6, 30)), D("0.80"))
        self.assertEqual(R.recargo_dominical(date(2026, 7, 1)), D("0.90"))
        self.assertEqual(R.recargo_dominical(date(2027, 7, 1)), D("1.00"))
        # Hora extra dominical diurna 115 % y nocturna 165 % sobre la hora (julio 2026)
        self.assertEqual(R.factor_hora("HEDD", date(2026, 8, 2)), D("2.15"))
        self.assertEqual(R.factor_hora("HEND", date(2026, 8, 2)), D("2.65"))

    def test_fondo_de_solidaridad_y_tabla_383(self):
        smmlv = D(1750905)
        self.assertEqual(R.fondo_solidaridad(smmlv * 3, smmlv), 0)
        self.assertEqual(R.fondo_solidaridad(smmlv * 4, smmlv), D("0.01"))
        self.assertEqual(R.fondo_solidaridad(smmlv * D("16.5"), smmlv), D("0.012"))
        self.assertEqual(R.fondo_solidaridad(smmlv * 21, smmlv), D("0.02"))
        uvt = D(52374)
        self.assertEqual(R.retencion_383(uvt * 95, uvt), 0)
        # 150 UVT: (150 − 95) × 19 % = 10,45 UVT = 547.308 → 547.000
        self.assertEqual(R.retencion_383(uvt * 150, uvt), 547000)

    def test_dias_comerciales(self):
        self.assertEqual(L.dias_entre(date(2026, 2, 1), date(2026, 2, 28)), 30)
        self.assertEqual(L.dias_entre(date(2026, 12, 16), date(2026, 12, 31)), 15)
        self.assertEqual(L.dias_entre(date(2026, 12, 11), date(2026, 12, 31)), 20)


class LiquidacionTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222")
        self.dic = Periodo.objects.create(empresa=self.e, desde=date(2026, 12, 1), hasta=date(2026, 12, 31))

    def test_salario_con_auxilio_extras_y_festivo(self):
        laura = empleado(self.e)
        Novedad.objects.create(periodo=self.dic, empleado=laura, tipo="HED", cantidad=4, fecha=date(2026, 12, 5))
        Novedad.objects.create(periodo=self.dic, empleado=laura, tipo="RDD", cantidad=8, fecha=date(2026, 12, 8))
        L.liquidar(self.dic)
        liq = Liquidacion.objects.get(empleado=laura)
        v = lineas(liq)
        # hora = 2.000.000 / 210 (42 h); HED 4 × 1,25; festivo 8 × 0,90
        self.assertEqual(v["Hora extra diurna (25 %) × 1,25"], 47619)
        self.assertEqual(v["Recargo dominical o festivo diurno × 0,9"], 68571)
        self.assertEqual(v["Auxilio de transporte"], 249095)
        self.assertEqual(liq.ibc, 2116190)
        self.assertEqual((v["Salud (4 %)"], v["Pensión (4 %)"]), (84648, 84648))
        self.assertNotIn("Retención en la fuente (procedimiento 1)", v)
        # Exonerada (art. 114-1): sin salud del empleador, ICBF ni SENA
        self.assertEqual(v["Pensión empleador (12 %)"], 253943)
        self.assertEqual(v["ARL clase 1 (0,522 %)"], 11047)
        self.assertEqual(v["Caja de compensación (4 %)"], 84648)
        self.assertNotIn("SENA (2 %)", v)
        self.assertEqual((v["Cesantías (8,33 %)"], v["Intereses sobre cesantías (12 % anual)"], v["Prima de servicios (8,33 %)"],
                          v["Vacaciones (4,17 %)"]), (197107, 23653, 197107, 83333))
        self.assertEqual((liq.devengado, liq.deducido, liq.neto), (2365285, 169296, 2195989))

    def test_salario_alto_retencion_fsp_y_parafiscales(self):
        ana = empleado(self.e, "1000000002", salario=20000000, dependientes=True)
        L.liquidar(self.dic)
        v = lineas(Liquidacion.objects.get(empleado=ana))
        self.assertNotIn("Auxilio de transporte", v)
        self.assertEqual(v["Fondo de Solidaridad Pensional (1 %)"], 200000)
        # Más de 10 salarios mínimos: no hay exoneración
        self.assertEqual((v["Salud empleador (8,5 %)"], v["ICBF (3 %)"], v["SENA (2 %)"]), (1700000, 600000, 400000))
        # Depuración: 20.000.000 − 1.800.000 aportes − 1.675.968 dependientes − 3.447.955 exenta (tope 790 UVT/año)
        # = 13.076.077 (249,67 UVT) → (249,67 − 150) × 28 % + 10 = 37,907 UVT = 1.985.334 → 1.985.000
        self.assertEqual(v["Retención en la fuente (procedimiento 1)"], 1985000)

    def test_ingreso_en_el_mes_incapacidad_y_deduccion(self):
        nuevo = empleado(self.e, "1000000003", salario=1750905, fecha_ingreso=date(2026, 12, 11))
        Novedad.objects.create(periodo=self.dic, empleado=nuevo, tipo="INC", cantidad=3)
        Novedad.objects.create(periodo=self.dic, empleado=nuevo, tipo="DED", valor=100000, descripcion="Anticipo")
        L.liquidar(self.dic)
        liq = Liquidacion.objects.get(empleado=nuevo)
        v = lineas(liq)
        self.assertEqual(liq.dias, 20)
        self.assertEqual(v["Salario básico"], 992180)  # 17 días × 58.363,5
        # La incapacidad no baja de un salario mínimo diario
        self.assertEqual(v["Incapacidad enfermedad general (66,67 %)"], 175091)
        self.assertEqual(v["Anticipo"], 100000)
        self.assertEqual(v["Auxilio de transporte"], 141154)  # 17 días

    def test_aprendices(self):
        lectiva = empleado(self.e, "1000000004", salario=1313179, contrato="APR")  # 75 % del mínimo
        productiva = empleado(self.e, "1000000005", salario=1750905, contrato="APP")
        L.liquidar(self.dic)
        v1, v2 = (lineas(Liquidacion.objects.get(empleado=x)) for x in (lectiva, productiva))
        self.assertEqual(v1["Apoyo de sostenimiento"], 1313179)
        self.assertNotIn("Salud (4 %)", v1)
        self.assertEqual(v1["Salud aprendiz (12,5 %)"], 218863)
        self.assertNotIn("Cesantías (8,33 %)", v1)
        self.assertEqual((v2["Salud (4 %)"], v2["Pensión (4 %)"]), (70036, 70036))
        self.assertIn("Cesantías (8,33 %)", v2)
        with self.assertRaises(Exception):
            empleado(self.e, "1000000006", salario=1000000, contrato="APR").full_clean()

    def test_quincenas_retencion_en_la_segunda(self):
        ana = empleado(self.e, "1000000002", salario=20000000, dependientes=True)
        self.dic.delete()
        q1 = Periodo.objects.create(empresa=self.e, tipo="QUI", desde=date(2026, 12, 1), hasta=date(2026, 12, 15))
        q2 = Periodo.objects.create(empresa=self.e, tipo="QUI", desde=date(2026, 12, 16), hasta=date(2026, 12, 31))
        L.liquidar(q1)
        L.liquidar(q2)
        v1, v2 = (lineas(Liquidacion.objects.get(periodo=q, empleado=ana)) for q in (q1, q2))
        self.assertEqual(v1["Salario básico"], 10000000)
        self.assertNotIn("Retención en la fuente (procedimiento 1)", v1)
        self.assertEqual(v2["Retención en la fuente (procedimiento 1)"], 1985000)  # igual que el mes completo

    def test_aprobar_cuadra_cuentas_por_area_y_fondo(self):
        from empresas import puc
        from nomina.models import ConfiguracionNomina

        puc.aplicar(self.e)
        ana = empleado(self.e, eps="Sanitas", fondo_pension="Porvenir", fondo_cesantias="Protección S.A.")
        empleado(self.e, "1000000007", area="COS", eps="Sanitas", fondo_pension="Porvenir",
                 fondo_cesantias="Protección S.A.")
        L.liquidar(self.dic)
        with self.assertRaisesMessage(L.ErrorNomina, "ARL de la empresa"):
            L.aprobar(self.dic, None)
        ConfiguracionNomina.objects.update_or_create(empresa=self.e, defaults={"arl": "ARL Sura", "caja": "Comfenalco Cartagena"})
        previa, faltan = L.asiento(self.dic)
        self.assertEqual(faltan, [])
        ana.eps = "EPS Inventada"
        ana.save()
        self.assertIn("lista oficial", L.asiento(self.dic)[1][0])
        ana.eps = "Sanitas"
        ana.save()
        self.assertTrue(CuentaPUC.objects.filter(empresa=self.e, codigo="720506", movimiento=True).exists())  # viene del PUC
        self.assertEqual(CuentaPUC.objects.filter(empresa=self.e, codigo__startswith="237005", codigo__regex=r"^\d{8}$").count(),
                         24)  # el PUC trae las auxiliares de todas las EPS
        movs = L.aprobar(self.dic, None)
        self.assertEqual(sum(m.debito for m in movs), sum(m.credito for m in movs))
        liqs = Liquidacion.objects.all()
        self.assertEqual(sum(m.debito for m in movs), sum(l.devengado + l.aportes + l.provisiones for l in liqs))
        codigos = {m.cuenta.codigo for m in movs}
        self.assertTrue({"510506", "720506", "510570", "720570"} <= codigos, codigos)  # gasto de administración y costo
        aux = {m.cuenta.codigo[:6]: m.cuenta.nombre for m in movs if len(m.cuenta.codigo) == 8}
        self.assertEqual((aux["237005"], aux["238030"], aux["237006"], aux["251010"]),
                         ("EPS SANITAS", "PORVENIR", "ARL SURA", "PROTECCION"))
        self.assertEqual({m.cuenta.codigo for m in movs if m.cuenta.codigo.startswith("237010")} >= {"23701013"}, True)
        self.assertEqual(CuentaPUC.objects.get(empresa=self.e, codigo="23700502").nombre, "EPS SANITAS")  # código fijo
        from empresas.puc import ErrorPUC, activar, crear_auxiliar

        with self.assertRaises(ErrorPUC):
            crear_auxiliar(self.e, "237005", "Mi EPS")
        with self.assertRaises(ErrorPUC):
            activar(self.e, "23700502", False)
        self.assertTrue(all(m.cuenta.movimiento for m in movs))
        with self.assertRaisesMessage(L.ErrorNomina, "ya está aprobado"):
            L.liquidar(self.dic)


class ApiNominaTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222")
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        P.usuario("aux", self.org, accesos=[(self.e, "AUX")])
        self.conta, self.aux = P.cliente("conta", self.e), P.cliente("aux", self.e)

    def test_flujo_completo(self):
        r = self.aux.post("/api/nomina/empleados/", {"nombres": "Pedro", "apellidos": "Prueba", "documento": "1000000009",
                                                     "fecha_ingreso": "2026-01-01", "salario": "1000000"}, format="json")
        self.assertIn("mínimo legal (1.750.905)", str(r.data["salario"]))
        r = self.aux.post("/api/nomina/empleados/", {"nombres": "Pedro", "apellidos": "Prueba", "documento": "1000000009",
                                                     "fecha_ingreso": "2026-01-01", "salario": "2000000"}, format="json")
        pedro = r.data["id"]
        p = self.aux.post("/api/nomina/periodos/", {"tipo": "MEN", "anio": 2026, "mes": 12}, format="json").data
        self.assertEqual(self.aux.post("/api/nomina/periodos/", {"tipo": "QUI", "anio": 2026, "mes": 12, "quincena": 2},
                                       format="json").status_code, 400)  # se cruza con el mensual
        r = self.aux.post(f"/api/nomina/periodos/{p['id']}/novedades/", {"empleado": pedro, "tipo": "HED", "cantidad": 4,
                                                                          "fecha": "2026-12-05"}, format="json")
        self.assertEqual(r.status_code, 201)
        r = self.aux.post(f"/api/nomina/periodos/{p['id']}/liquidar/")
        self.assertEqual((r.data["estado"], r.data["totales"]["neto"]), ("LIQ", 2000000 + 249095 + 47619 - 81905 - 81905))
        self.assertTrue(r.data["faltan_cuentas"])
        self.assertEqual(self.aux.post(f"/api/nomina/periodos/{p['id']}/aprobar/").status_code, 403)
        d = self.aux.get(f"/api/nomina/liquidaciones/{r.data['liquidaciones'][0]['id']}/").data
        self.assertEqual(d["empleado"], "Pedro Prueba")
        from empresas import puc

        puc.aplicar(self.e)
        self.conta.put("/api/nomina/configuracion/", {"arl": "ARL Sura", "caja": "Comfenalco Cartagena"}, format="json")
        self.aux.patch(f"/api/nomina/empleados/{pedro}/", {"eps": "Sanitas", "fondo_pension": "Porvenir",
                                                         "fondo_cesantias": "Porvenir"}, format="json")
        r = self.conta.post(f"/api/nomina/periodos/{p['id']}/aprobar/")
        self.assertEqual(r.data["estado"], "APR")
        self.assertEqual(self.aux.post(f"/api/nomina/periodos/{p['id']}/novedades/", {"empleado": pedro, "tipo": "HED",
                                                                                      "cantidad": 1}, format="json").status_code, 400)

    def test_aislamiento_y_modulo(self):
        otra = P.empresa(self.org, "900333444")
        ajeno = empleado(otra, "1000000020")
        self.assertEqual(self.conta.get(f"/api/nomina/empleados/{ajeno.id}/").status_code, 404)
        p = self.conta.post("/api/nomina/periodos/", {"tipo": "MEN", "anio": 2026, "mes": 12}, format="json").data
        r = self.conta.post(f"/api/nomina/periodos/{p['id']}/novedades/", {"empleado": ajeno.id, "tipo": "BON", "valor": 1},
                            format="json")
        self.assertEqual(r.status_code, 400)
        sin_nomina = P.empresa(self.org, "900555666", modulos=["POS"])
        P.usuario("x", self.org, accesos=[(sin_nomina, "CON")])
        self.assertEqual(P.cliente("x", sin_nomina).get("/api/nomina/").status_code, 403)
        P.usuario("cli", cliente_de=self.e)
        self.assertEqual(P.cliente("cli", self.e).get("/api/nomina/empleados/").status_code, 403)
