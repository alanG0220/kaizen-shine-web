"""Producción con un plan de cuentas que solo trae las cuentas mayores de inventario (caso real: sin subcuentas 1405/1410)."""
from django.test import TestCase

from contabilidad.models import Comprobante, Pendiente
from contabilidad.origenes import publicar
from empresas.models import CuentaPUC
from inventario.models import AsientoInventario
from inventario.produccion import iniciar, planear, terminar
from inventario.tests import test_produccion as TP


class CuentasProduccionTest(TestCase):
    def setUp(self):
        TP.ProduccionTest.setUp(self)
        self.emp.programa_contable = "KAI"
        self.emp.save(update_fields=["programa_contable"])
        CuentaPUC.objects.filter(empresa=self.emp, codigo__regex=r"^14(05|10)").delete()
        for codigo, nombre, mov, activa in [("14", "Inventarios", False, True), ("1405", "Materias primas", False, True),
                                            ("140599", "Ajustes por inflación", True, False),
                                            ("1410", "Productos en proceso", False, True)]:
            CuentaPUC.objects.create(empresa=self.emp, codigo=codigo, nombre=nombre, movimiento=mov, activa=activa)

    def test_crea_la_subcuenta_y_contabiliza(self):
        iniciar(o := planear(self.salsa, 2))
        terminar(o)
        cods = set(CuentaPUC.objects.filter(empresa=self.emp, codigo__in=["140505", "141005"], movimiento=True).values_list("codigo", flat=True))
        self.assertEqual(cods, {"140505", "141005"})
        self.assertEqual(Comprobante.objects.filter(empresa=self.emp, origen__startswith=f"inventario.orden:{o.pk}|").count(), 2)

    def test_reintento_completa_las_lineas_sin_cuenta(self):
        iniciar(o := planear(self.salsa, 2))
        Comprobante.objects.filter(origen__startswith=f"inventario.orden:{o.pk}|").delete()
        AsientoInventario.objects.filter(orden=o).update(cuenta=None)  # como quedaron las órdenes antes del arreglo
        self.assertIsNotNone(publicar(f"inventario.orden:{o.pk}|inicio"))
        self.assertFalse(AsientoInventario.objects.filter(orden=o, cuenta__isnull=True).exists())
        self.assertFalse(Pendiente.objects.filter(empresa=self.emp).exists())
