"""Motor de causación: asiento cuadrado, retenciones con cuentas predeterminadas, aprendizaje y bandeja."""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase

from config import pruebas as P
from documentos.causacion import NoSePuedeAprobar, aprobar, aprobar_lote, causar, causar_pendientes, vigente
from documentos.models import Documento, LineaDocumento
from empresas.models import CuentaPUC, FormaPago, Impuesto, Sede
from terceros.models import ReglaTercero, Tercero
from tributario.models import TablaTarifas
from tributario.servicios import validar

D = Decimal


class CausacionTest(TestCase):
    def setUp(self):
        self.contador = User.objects.create_user("validador")
        for t in TablaTarifas.objects.all():
            validar(t, self.contador)
        self.org = P.org()
        self.emp = P.empresa(self.org, "901000111", "Ahí te dejo Madrid")
        self.emp.agente_retencion_iva = True
        self.emp.municipios_ica = "11001"
        self.emp.aprobacion_automatica = True
        self.emp.save()
        self.sede = Sede.objects.create(empresa=self.emp, nombre="Madrid", centro_costo="01", municipio="11001")
        cta = lambda codigo, nombre: CuentaPUC.objects.create(empresa=self.emp, codigo=codigo, nombre=nombre)
        self.costo = cta("61400501", "Costo restaurante")
        self.gasto = cta("51950501", "Gastos diversos")
        Impuesto.objects.create(empresa=self.emp, tipo="IVA", nombre="IVA 19%", porcentaje=19,
                                cuenta=cta("24081001", "IVA descontable 19%"))
        FormaPago.objects.create(empresa=self.emp, nombre="Crédito proveedores", es_credito=True, por_defecto=True,
                                 cuenta=cta("22050501", "Proveedores nacionales"))
        self.prov = Tercero.objects.create(nit="900123456", dv="1", nombre="Carnes del Norte SAS", responsabilidades="O-48",
                                           declarante=True, ciiu="1011", tipo_persona="1", municipio="11001")
        self.n = 0

    def documento(self, base=D("2000000"), iva=D("380000"), tipo="FC", lineas=None):
        self.n += 1
        d = Documento.objects.create(
            empresa=self.emp, sede=self.sede, tercero=self.prov, cufe=f"cufe-{self.n}", tipo=tipo, prefijo="FE",
            numero=str(self.n), fecha=date(2026, 8, 10), subtotal=base, iva=iva, total=base + iva, forma_pago="2",
            tiene_xml=True)
        for i, (desc, b, v) in enumerate(lineas or [("PUNTA DE ANCA", base, iva)], start=1):
            LineaDocumento.objects.create(documento=d, orden=i, descripcion=desc, cantidad=1, base=b, iva=v,
                                          tarifa_iva=D("19") if v else 0)
        return d

    def movs(self, c):
        return {(m.clase, m.cuenta.codigo if m.cuenta else None): (m.debito, m.credito) for m in c.movimientos.select_related("cuenta")}

    def test_asiento_completo_y_cuadrado(self):
        d = self.documento()
        c = causar(d, self.contador, cuentas_por_linea={d.lineas.get().id: self.costo.id})
        m = self.movs(c)
        self.assertEqual(m[("GAS", "61400501")], (D("2000000"), 0))
        self.assertEqual(m[("IVA", "24081001")], (D("380000"), 0))
        rtf = c.movimientos.get(clase="RET", cuenta__codigo__startswith="236540")
        self.assertEqual(rtf.credito, D("50000"))  # 2,5 % compras
        riv = c.movimientos.get(clase="RET", cuenta__codigo__startswith="2367")
        self.assertEqual(riv.credito, D("57000"))  # 15 % del IVA
        ric = c.movimientos.get(clase="RET", cuenta__codigo__startswith="2368")
        self.assertEqual(ric.credito, D("22080"))  # 11,04 por mil, tarifa residual
        self.assertEqual(ric.cuenta.nombre, ric.descripcion)  # cada tarifa en su propia cuenta
        self.assertEqual(m[("CXP", "22050501")], (0, D("2250920")))
        debitos = sum(x.debito for x in c.movimientos.all())
        creditos = sum(x.credito for x in c.movimientos.all())
        self.assertEqual(debitos, creditos)
        self.assertTrue(c.completa)
        self.assertTrue(all(x.centro_costo == "01" for x in c.movimientos.all()))
        self.assertTrue(any("tarifa residual" in a for a in c.avisos.splitlines()))

    def test_sin_historial_queda_incompleta_y_no_se_aprueba(self):
        d = self.documento()
        c = causar(d)
        self.assertFalse(c.completa)
        self.assertEqual(d.estado, "PRO")
        with self.assertRaises(NoSePuedeAprobar):
            aprobar(d, self.contador)

    def test_aprende_y_a_la_tercera_queda_automatica(self):
        for i in range(3):
            d = self.documento()
            c = causar(d, self.contador)
            gasto = c.movimientos.get(clase="GAS")
            aprobar(d, self.contador, cambios={gasto.id: self.costo.id} if i == 0 else None)
            d.refresh_from_db()
            self.assertEqual(d.estado, "APR")
        regla = ReglaTercero.objects.get(empresa=self.emp, tercero=self.prov)
        self.assertTrue(regla.automatica)
        self.assertEqual(regla.concepto_retencion, "COMPRAS_GENERALES")
        # La cuarta factura del proveedor se causa y se aprueba sola
        d = self.documento()
        c = causar(d)
        self.assertEqual(c.origen, "regla_automatica")
        self.assertEqual(c.movimientos.get(clase="GAS").cuenta, self.costo)
        self.assertEqual(d.estado, "APR")

    def test_correccion_cambia_la_cuenta_y_reinicia(self):
        for _ in range(2):
            d = self.documento()
            c = causar(d, cuentas_por_linea={self.documento_linea(d): self.costo.id})
            aprobar(d, self.contador)
        d = self.documento()
        c = causar(d)
        aprobar(d, self.contador, cambios={c.movimientos.get(clase="GAS").id: self.gasto.id})
        regla = ReglaTercero.objects.get(empresa=self.emp, tercero=self.prov)
        self.assertEqual((regla.cuenta, regla.aprobaciones_seguidas, regla.automatica), (self.gasto, 0, False))

    def documento_linea(self, d):
        return d.lineas.get().id

    def test_no_se_cambian_a_mano_impuestos_ni_retenciones(self):
        d = self.documento()
        c = causar(d, cuentas_por_linea={self.documento_linea(d): self.costo.id})
        iva = c.movimientos.get(clase="IVA")
        with self.assertRaises(NoSePuedeAprobar):
            aprobar(d, self.contador, cambios={iva.id: self.gasto.id})
        otra = P.empresa(self.org, "901000222")
        ajena = CuentaPUC.objects.create(empresa=otra, codigo="61400501", nombre="De otra empresa")
        with self.assertRaises(NoSePuedeAprobar):
            aprobar(d, self.contador, cambios={c.movimientos.get(clase="GAS").id: ajena.id})

    def test_nota_credito_invierte_el_asiento(self):
        d = self.documento(base=D("100000"), iva=D("19000"), tipo="NC")
        c = causar(d, cuentas_por_linea={self.documento_linea(d): self.costo.id})
        m = self.movs(c)
        self.assertEqual(m[("GAS", "61400501")], (0, D("100000")))
        self.assertEqual(m[("CXP", "22050501")], (D("119000"), 0))  # base menor que la mínima: sin retenciones

    def test_avisos_de_configuracion_y_diferencias(self):
        Impuesto.objects.filter(empresa=self.emp, tipo="IVA").delete()
        d = self.documento()
        d.subtotal = D("2100000")  # el XML no cuadra con las líneas
        d.retenciones_informadas = D("1")
        d.save()
        c = causar(d, cuentas_por_linea={self.documento_linea(d): self.costo.id})
        texto = c.avisos
        self.assertIn("IVA del 19 %", texto)
        self.assertIn("revise descuentos", texto)
        self.assertIn("informó retenciones", texto)
        self.assertFalse(c.completa)

    def test_sin_tablas_validadas_avisa_y_no_retiene(self):
        TablaTarifas.objects.update(estado="BOR")
        d = self.documento()
        c = causar(d, cuentas_por_linea={self.documento_linea(d): self.costo.id})
        self.assertFalse(c.movimientos.filter(clase="RET").exists())
        self.assertIn("No se calcularon retenciones", c.avisos)

    def test_versiones_y_lote(self):
        d1, d2 = self.documento(), self.documento()
        causar(d1, cuentas_por_linea={self.documento_linea(d1): self.costo.id})
        causar(d1, cuentas_por_linea={self.documento_linea(d1): self.gasto.id})
        self.assertEqual(vigente(d1).version, 2)
        causar(d2)  # incompleta
        aprobados, errores = aprobar_lote(self.emp, [d1.id, d2.id, 999999], self.contador)
        self.assertEqual(aprobados, [d1.id])
        self.assertIn("Faltan cuentas", errores[d2.id])
        self.assertIn(999999, errores)

    def test_causar_pendientes(self):
        self.documento()
        sin_tercero = self.documento()
        Documento.objects.filter(pk=sin_tercero.pk).update(tercero=None)
        r = causar_pendientes(self.emp)
        self.assertEqual(r, {"causados": 1, "pendientes": 1})
        self.assertEqual(Documento.objects.get(pk=sin_tercero.pk).estado, "PEN")


class BandejaApiTest(TestCase):
    def setUp(self):
        CausacionTest.setUp(self)
        self.d = CausacionTest.documento(self)
        P.usuario("con", self.org, accesos=[(self.emp, "CON")])
        P.usuario("aux", self.org, accesos=[(self.emp, "AUX")])
        P.usuario("cli", cliente_de=self.emp)

    def test_flujo_auxiliar_revisa_contador_aprueba(self):
        aux, con = P.cliente("aux", self.emp), P.cliente("con", self.emp)
        r = aux.post(f"/api/documentos/{self.d.id}/causacion/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        gasto = next(m for m in r.data["causacion"]["movimientos"] if m["clase"] == "GAS")
        self.assertIsNone(gasto["cuenta_id"])
        # El auxiliar no aprueba, pero corrige y marca revisado
        self.assertEqual(aux.post(f"/api/documentos/{self.d.id}/aprobar/", {}, format="json").status_code, 403)
        r = aux.post(f"/api/documentos/{self.d.id}/aprobar/",
                     {"cambios": {str(gasto["id"]): self.costo.id}, "solo_revisar": True}, format="json")
        self.assertEqual(r.data["documento"]["estado"], "REV")
        self.assertTrue(r.data["causacion"]["cuadra"])
        r = con.post("/api/documentos/aprobar-lote/", {"ids": [self.d.id]}, format="json")
        self.assertEqual(r.data["aprobados"], [self.d.id])
        self.assertEqual(con.get(f"/api/documentos/{self.d.id}/causacion/").data["documento"]["estado"], "APR")
        self.assertEqual(len(con.get("/api/cuentas/?buscar=6140").data), 1)

    def test_cliente_no_causa_ni_aprueba_y_otra_empresa_no_ve(self):
        cli = P.cliente("cli", self.emp)
        self.assertEqual(cli.post(f"/api/documentos/{self.d.id}/causacion/", {}, format="json").status_code, 403)
        self.assertEqual(cli.post("/api/documentos/aprobar-lote/", {"ids": [self.d.id]}, format="json").status_code, 403)
        otra = P.empresa(self.org, "901000333")
        P.usuario("aux2", self.org, accesos=[(otra, "AUX")])
        self.assertEqual(P.cliente("aux2", otra).get(f"/api/documentos/{self.d.id}/causacion/").status_code, 404)


class CausacionConListadoTest(CausacionTest):
    """Documentos que solo vienen en el listado de la DIAN (sin XML)."""

    def documento_listado(self, base=D("100000"), iva=D("19000"), inc=D("0")):
        self.n += 1
        return Documento.objects.create(
            empresa=self.emp, sede=self.sede, tercero=self.prov, cufe=f"lst-{self.n}", prefijo="FE", numero=str(self.n),
            fecha=date(2026, 8, 10), subtotal=base, iva=iva, inc=inc, total=base + iva + inc, forma_pago="2",
            tiene_xml=False, en_listado_dian=True)

    def test_gasto_se_causa_a_nivel_de_cuenta(self):
        d = self.documento_listado(base=D("200000"), iva=D("10000"))  # 5 %
        Impuesto.objects.create(empresa=self.emp, tipo="IVA", nombre="IVA 5%", porcentaje=5,
                                cuenta=CuentaPUC.objects.create(empresa=self.emp, codigo="24081002", nombre="IVA 5%"))
        ReglaTercero.objects.create(empresa=self.emp, tercero=self.prov, cuenta=self.gasto)
        c = causar(d, self.contador)
        m = self.movs(c)
        self.assertEqual(m[("GAS", "51950501")], (D("200000"), 0))
        self.assertEqual(m[("IVA", "24081002")], (D("10000"), 0))  # tarifa deducida del listado
        self.assertIn("listado de la DIAN", c.avisos)
        t = c.movimientos.all()
        self.assertEqual(sum(x.debito for x in t), sum(x.credito for x in t))

    def test_inventario_pide_el_xml(self):
        inv = CuentaPUC.objects.create(empresa=self.emp, codigo="14050501", nombre="Materias primas")
        ReglaTercero.objects.create(empresa=self.emp, tercero=self.prov, cuenta=inv)
        d = self.documento_listado()
        with self.assertRaises(NoSePuedeAprobar) as e:
            causar(d, self.contador)
        self.assertIn("inventario", str(e.exception))
        r = causar_pendientes(self.emp, self.contador)
        self.assertEqual((r["causados"], r["pendientes"]), (0, 1))
        d.refresh_from_db()
        self.assertEqual((d.estado, d.motivo_pendiente[:20]), ("PEN", "Compra de inventario"))

    def test_no_se_corrige_a_inventario_sin_xml(self):
        d = self.documento_listado()
        c = causar(d, self.contador)
        gasto = c.movimientos.get(clase="GAS")
        inv = CuentaPUC.objects.create(empresa=self.emp, codigo="14350501", nombre="Mercancías")
        with self.assertRaises(NoSePuedeAprobar):
            aprobar(d, self.contador, cambios={gasto.id: inv.id})
