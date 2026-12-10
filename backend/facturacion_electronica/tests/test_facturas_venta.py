"""Facturas de venta desde el portal y su contabilización al ser aceptadas (envío a la DIAN simulado)."""
from datetime import date, timedelta
from decimal import Decimal as D
from unittest import mock

from django.test import TestCase

from config import pruebas as P
from contabilidad.models import Comprobante, Pendiente
from empresas import puc
from facturacion_electronica.models import Ambiente, ConfiguracionEmisor, DocumentoElectronico, ResolucionNumeracion
from facturacion_electronica.motor import emision as E
from facturacion_electronica.motor import soap as S
from facturacion_electronica.tests.test_motor import P12
from terceros.models import Tercero

ACEPTA = S.Respuesta(valido=True, codigo="00", descripcion="Procesado Correctamente")


class FacturasVentaTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", "Empresa Prueba SAS", programa="KAI")
        self.e.dv = "5"
        self.e.save()
        puc.aplicar(self.e)
        self.c = ConfiguracionEmisor.objects.create(empresa=self.e, ambiente=Ambiente.PRODUCCION)
        E.guardar_credenciales(self.c, software_id="sw", pin="12345", p12=P12, clave_p12="clave-p12")
        hoy = date.today()
        ResolucionNumeracion.objects.create(emisor=self.c, tipo_documento="01", numero_resolucion="18760000999",
                                            fecha_resolucion=hoy, prefijo="FE", desde=1, hasta=1000,
                                            vigencia_desde=hoy - timedelta(days=1), vigencia_hasta=hoy + timedelta(days=365),
                                            clave_tecnica_cifrada=E.cifrar("clave-tecnica"))
        self.cliente = Tercero.objects.create(nit="800555444", dv="1", nombre="Cliente Ficticio SAS", tipo_persona="1")
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        self.api = P.cliente("conta", self.e)
        self.lineas = [{"descripcion": "Servicio de prueba", "cantidad": 2, "precio": 100000, "iva": 19},
                       {"descripcion": "Almuerzo de prueba", "cantidad": 1, "precio": 50000, "inc": 8}]

    def facturar(self, **kw):
        with mock.patch.object(S, "enviar_documento", return_value=ACEPTA):
            return self.api.post("/api/fe/facturas/", {"tercero": self.cliente.id, "lineas": self.lineas, **kw}, format="json")

    def test_sin_cuentas_queda_pendiente_y_con_cuentas_se_contabiliza_y_cruza_la_nota(self):
        r = self.facturar(forma_pago="2", vence=str(date.today() + timedelta(days=30)))
        self.assertEqual((r.status_code, r.data["estado"]), (201, "ACE"), r.data)
        self.assertIn("Configure en Facturación electrónica", Pendiente.objects.get(empresa=self.e).error)
        # Cuentas sugeridas → se guardan y se reintenta
        cuentas = self.api.get("/api/fe/cuentas/").data
        r2 = self.api.post("/api/fe/cuentas/", {k: v["sugerida_id"] for k, v in cuentas.items()}, format="json")
        self.assertEqual(r2.data["cuenta_iva"]["texto"][:6], "240805")
        self.api.post("/api/contabilidad/pendientes/reintentar/")
        comp = Comprobante.objects.get(empresa=self.e, origen=f"fe.documento:{r.data['id']}")
        movs = {m.cuenta.codigo[:6]: (m.debito, m.credito, m.documento) for m in comp.movimientos.select_related("cuenta")}
        self.assertEqual(movs["130505"], (D("292000.00"), 0, "FE1"))  # 200.000 + 38.000 IVA + 50.000 + 4.000 INC
        self.assertEqual(movs["240805"][1], D("38000.00"))
        self.assertEqual(movs["240825"][1], D("4000.00"))
        self.assertEqual(sum(v[1] for k, v in movs.items() if k.startswith("41")), D("250000.00"))
        cartera = self.api.get("/api/contabilidad/cartera/", {"tipo": "CXC"}).data
        self.assertEqual(cartera["total"], D("292000.00"))
        # Nota crédito de anulación: invierte el asiento y salda la cartera de esa factura
        fac = DocumentoElectronico.objects.get(pk=r.data["id"])
        with mock.patch.object(S, "enviar_documento", return_value=ACEPTA):
            n = self.api.post(f"/api/fe/documentos/{fac.id}/nota/", {"clase": "NC", "concepto": "2"}, format="json")
        self.assertEqual(n.status_code, 201, n.data)
        nc = Comprobante.objects.get(empresa=self.e, origen=f"fe.documento:{n.data['id']}")
        self.assertEqual(nc.movimientos.get(cuenta__codigo__startswith="1305").credito, D("292000.00"))
        self.assertEqual(self.api.get("/api/contabilidad/cartera/", {"tipo": "CXC"}).data["total"], 0)

    def test_contado_va_a_caja_y_validaciones(self):
        cuentas = self.api.get("/api/fe/cuentas/").data
        self.api.post("/api/fe/cuentas/", {k: v["sugerida_id"] for k, v in cuentas.items()}, format="json")
        r = self.facturar(forma_pago="1")
        comp = Comprobante.objects.get(origen=f"fe.documento:{r.data['id']}")
        self.assertTrue(comp.movimientos.filter(cuenta__codigo__startswith="1105", debito=D("292000.00")).exists())
        # Contado con tarjeta: queda por cobrar a la franquicia en la auxiliar de la 1305
        self.api.post("/api/contabilidad/recaudos/preparar/", {}, format="json")
        self.assertEqual(self.api.get("/api/fe/cuentas/").data["cuenta_tarjeta"]["sugerida"][:8], "13050501")
        self.api.post("/api/fe/cuentas/", {"cuenta_tarjeta": self.api.get("/api/fe/cuentas/").data["cuenta_tarjeta"]["sugerida_id"]},
                      format="json")
        r = self.facturar(forma_pago="1", medio_pago="48")
        comp = Comprobante.objects.get(origen=f"fe.documento:{r.data['id']}")
        self.assertTrue(comp.movimientos.filter(cuenta__codigo="13050501", debito=D("292000.00")).exists())
        self.assertIn("vencimiento", self.facturar(forma_pago="2").data["error"])
        self.assertIn("cliente", self.api.post("/api/fe/facturas/", {"lineas": self.lineas}, format="json").data["error"])
        # Rechazada por la DIAN: no se contabiliza
        with mock.patch.object(S, "enviar_documento", return_value=S.Respuesta(valido=False, codigo="99", errores=["Regla"])):
            r = self.api.post("/api/fe/facturas/", {"tercero": self.cliente.id, "lineas": self.lineas}, format="json")
        self.assertEqual(r.data["estado"], "REC")
        self.assertFalse(Comprobante.objects.filter(origen=f"fe.documento:{r.data['id']}").exists())

    def test_buscar_y_crear_cliente(self):
        self.assertEqual(self.api.get("/api/fe/clientes/", {"q": "Ficticio"}).data[0]["nit"], "800555444")
        r = self.api.post("/api/fe/clientes/", {"nit": "1.020.304.050", "nombre": "Persona Ficticia", "tipo_persona": "2"}, format="json")
        self.assertEqual((r.status_code, r.data["nit"], r.data["dv"]), (201, "1020304050", ""))
        self.assertIn("ya existe", self.api.post("/api/fe/clientes/", {"nit": "1020304050", "nombre": "X"}, format="json").data["error"])

    def test_en_habilitacion_no_se_contabiliza(self):
        self.c.ambiente = Ambiente.HABILITACION
        self.c.save()
        r = self.facturar(forma_pago="1")
        self.assertFalse(Comprobante.objects.filter(origen=f"fe.documento:{r.data['id']}").exists())
        self.assertFalse(Pendiente.objects.exists())
