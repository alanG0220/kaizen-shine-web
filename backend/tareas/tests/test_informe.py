"""Informe mensual al cliente (datos ficticios)."""
from datetime import date
from decimal import Decimal as D
from unittest import mock

from django.test import TestCase

from config import pruebas as P
from contabilidad import servicios as S
from contabilidad.models import Clase
from empresas import modulos as M
from empresas import puc
from empresas.models import CuentaPUC
from tareas.importar import importar_control
from tareas.models import FichaCliente, InformeMensual, Obligacion, SeguimientoCliente, Tarea
from tareas.tests.test_tareas import hojas_de_prueba


class InformeTest(TestCase):
    def setUp(self):
        self.org = P.org("Firma Informe")
        importar_control(self.org, hojas_de_prueba())
        self.e = P.empresa(self.org, "900888999", "Cafe Ficticio SAS", programa="KAI")
        P.usuario("jefe-inf", self.org, admin_org=True)
        self.c = P.cliente("jefe-inf", self.e)
        FichaCliente.objects.update_or_create(empresa=self.e, defaults={"correo_avisos": "gerencia@cafe.test"})
        M.agregar(self.e, ["CONT"])
        puc.aplicar(self.e)
        caja = CuentaPUC.objects.get(empresa=self.e, codigo="110505")
        ing = CuentaPUC.objects.get(empresa=self.e, codigo="414015")
        gas = CuentaPUC.objects.filter(empresa=self.e, codigo__startswith="5135", movimiento=True).first()
        L = S.Linea
        S.contabilizar(self.e, date(2026, 10, 10), Clase.MANUAL, [L(cuenta=caja, debito=D(800)), L(cuenta=ing, credito=D(800))], "venta oct")
        S.contabilizar(self.e, date(2026, 11, 10), Clase.MANUAL, [L(cuenta=caja, debito=D(1000)), L(cuenta=ing, credito=D(1000))], "venta nov")
        S.contabilizar(self.e, date(2026, 11, 12), Clase.MANUAL, [L(cuenta=gas, debito=D(300)), L(cuenta=caja, credito=D(300))], "gasto nov")
        ob = Obligacion.objects.filter(responsabilidad__organizacion=self.org).first()
        Tarea.objects.create(organizacion=self.org, empresa=self.e, obligacion=ob, periodo="Octubre 2026", fecha_limite=date(2026, 11, 18),
                             estado=Tarea.Estado.PAGADA, numero_formulario="3501234", valor_pagado=D(150000))
        Tarea.objects.create(organizacion=self.org, empresa=self.e, obligacion=ob, periodo="Noviembre 2026", fecha_limite=date(2026, 12, 16))
        s = SeguimientoCliente.objects.create(empresa=self.e, texto="Reunión", compromiso="Enviar extractos de noviembre", fecha_compromiso=date(2026, 12, 5))
        SeguimientoCliente.objects.filter(pk=s.pk).update(creado="2026-11-25T15:00:00Z")

    def test_borrador_emitir_y_enviar(self):
        url = f"/api/tareas/clientes/{self.e.id}/informe/"
        d = self.c.get(url + "?periodo=2026-11").data
        self.assertEqual(d["estado"], "BOR")
        m = d["datos"]["contable"]["mes"]
        self.assertEqual((m["ingresos"], m["gastos"], m["utilidad"], m["margen"]), (D(1000), D(300), D(700), 70.0))
        self.assertEqual(d["datos"]["contable"]["anterior"]["ingresos"], D(800))
        self.assertEqual(d["datos"]["contable"]["anio"]["ingresos"], D(1800))
        self.assertEqual([t["numero_formulario"] for t in d["datos"]["impuestos"]["vencieron"]], ["3501234"])
        self.assertEqual(len(d["datos"]["impuestos"]["proximas"]), 1)
        self.assertEqual(d["datos"]["compromisos"][0]["compromiso"], "Enviar extractos de noviembre")
        self.assertIn("$150.000", d["html"])
        self.assertIn("noviembre de 2026", d["html"])
        # Comentarios y emisión: queda congelado aunque cambie la contabilidad
        self.c.post(url, {"periodo": "2026-11", "observaciones": "Buen mes de ventas.", "accion": "emitir"}, format="json")
        caja = CuentaPUC.objects.get(empresa=self.e, codigo="110505")
        ing = CuentaPUC.objects.get(empresa=self.e, codigo="414015")
        S.contabilizar(self.e, date(2026, 11, 20), Clase.MANUAL, [S.Linea(cuenta=caja, debito=D(5)), S.Linea(cuenta=ing, credito=D(5))], "tarde")
        d = self.c.get(url + "?periodo=2026-11").data
        self.assertEqual((d["estado"], D(d["datos"]["contable"]["mes"]["ingresos"])), ("EMI", D(1000)))
        self.assertIn("Buen mes de ventas.", d["html"])
        self.assertEqual(self.c.post(url, {"periodo": "2026-11", "observaciones": "x"}, format="json").status_code, 400)
        with mock.patch("config.correo.enviar_correo", return_value=True) as enviar:
            r = self.c.post(url, {"periodo": "2026-11", "accion": "enviar"}, format="json")
        self.assertEqual((r.status_code, r.data["enviado_a"]), (200, "gerencia@cafe.test"))
        self.assertIn("Buen mes de ventas.", enviar.call_args.args[2])
        self.assertTrue(SeguimientoCliente.objects.filter(empresa=self.e, tipo="COR").exists())
        self.assertEqual(self.c.get(f"/api/tareas/clientes/{self.e.id}/informes/").data[0]["periodo"], "2026-11")
        # Reabrir vuelve a borrador y recalcula
        d = self.c.post(url, {"periodo": "2026-11", "accion": "reabrir"}, format="json").data
        self.assertEqual((d["estado"], d["datos"]["contable"]["mes"]["ingresos"]), ("BOR", D(1005)))

    def test_cliente_sin_contabilidad_en_la_plataforma(self):
        otra = P.empresa(self.org, "900111333", "Siigo Ficticio SAS")
        d = self.c.get(f"/api/tareas/clientes/{otra.id}/informe/?periodo=2026-11").data
        self.assertIsNone(d["datos"]["contable"])
        self.assertIn("No vencieron obligaciones", d["html"])
        self.assertFalse(InformeMensual.objects.filter(empresa=otra).exists())
