"""Factura de compra manual por cuenta y por inventario. Datos ficticios."""
from datetime import date
from decimal import Decimal as D

from django.test import TestCase

from config import pruebas as P
from contabilidad.models import Comprobante
from empresas import puc
from empresas.models import CuentaPUC
from inventario.models import ProductoEmpresa, ProductoMaestro
from inventario.produccion import existencia
from terceros.models import Tercero


class FacturaCompraTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", programa="KAI")
        puc.aplicar(self.e)
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        self.c = P.cliente("conta", self.e)
        self.pro = Tercero.objects.create(nit="800000030", nombre="Proveedor Ficticio SAS", dv="1", tipo_persona="1")
        self.gasto = CuentaPUC.objects.filter(empresa=self.e, codigo__startswith="5135", movimiento=True).first()
        self.caja = CuentaPUC.objects.filter(empresa=self.e, codigo__startswith="1105", movimiento=True).first()
        CuentaPUC.objects.update_or_create(empresa=self.e, codigo="14050501",
                                           defaults={"nombre": "Materias primas ficticias", "movimiento": True, "activa": True})
        CuentaPUC.objects.update_or_create(empresa=self.e, codigo="22050501",
                                           defaults={"nombre": "Proveedores nacionales", "movimiento": True, "activa": True})
        maestro = ProductoMaestro.objects.first()
        self.prod = ProductoEmpresa.objects.create(empresa=self.e, producto=maestro, clase="MP", codigo_programa="P1")

    def datos(self, **kw):
        d = {"tercero": self.pro.id, "numero": "fc-100", "fecha": "2026-12-10", "forma": "credito", "retenciones": False,
             "lineas": [{"cuenta": self.gasto.id, "descripcion": "Aseo", "valor": "100000", "iva": "0"},
                        {"producto": self.prod.id, "cantidad": "10", "costo": "2000", "descuento": "1000", "iva": "0"}]}
        d.update(kw)
        return d

    def test_vista_y_registro_por_cuenta_e_inventario(self):
        r = self.c.post("/api/contabilidad/compras/", self.datos(), format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["base"], r.data["por_pagar"], r.data["inventario"]), (D("119000"), D("119000"), 1))
        self.assertFalse(Comprobante.objects.filter(clase="FCO").exists())  # la vista previa no registra
        r = self.c.post("/api/contabilidad/compras/", self.datos(registrar=True), format="json")
        self.assertEqual(r.status_code, 201, r.data)
        comp = Comprobante.objects.get(pk=r.data["id"])
        self.assertEqual(comp.clase, "FCO")
        self.assertEqual(existencia(self.prod), D("10"))
        self.prod.refresh_from_db()
        self.assertEqual(self.prod.costo_promedio, D("1900"))  # (20.000 − 1.000) / 10
        cxp = comp.movimientos.get(cuenta__codigo__startswith="22")
        self.assertEqual((cxp.credito, cxp.tercero_id, cxp.documento), (D("119000"), self.pro.id, "FC-100"))
        # la misma factura del mismo proveedor no se registra dos veces
        r = self.c.post("/api/contabilidad/compras/", self.datos(registrar=True), format="json")
        self.assertIn("ya está registrada", r.data["error"])

    def test_contado_e_iva_incluido(self):
        r = self.c.post("/api/contabilidad/compras/", self.datos(numero="FC-2", forma="contado", iva_incluido=True,
                        lineas=[{"cuenta": self.gasto.id, "valor": "119000", "iva": "19"}]), format="json")
        self.assertIn("caja o el banco", r.data["error"])
        r = self.c.post("/api/contabilidad/compras/", self.datos(numero="FC-2", forma="contado", cuenta_pago=self.caja.id,
                        iva_incluido=True, lineas=[{"cuenta": self.gasto.id, "valor": "119000", "iva": "19"}]), format="json")
        self.assertEqual((r.data["base"], r.data["iva"]), (D("100000"), D("19000")))
        self.assertEqual(r.data["lineas"][-1]["credito"], D("119000"))
        self.assertEqual(sum(x["debito"] for x in r.data["lineas"]), sum(x["credito"] for x in r.data["lineas"]))
