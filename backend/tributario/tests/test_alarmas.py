"""Alarmas tributarias, novedades normativas y tarifas de IVA e impoconsumo por vigencia."""
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase

from config import pruebas as P
from tributario.alarmas import alarmas, tarifas_para_facturar
from tributario.models import NovedadNormativa, TablaTarifas, TarifaImpuesto
from tributario.servicios import nueva_version


class AlarmasTest(TestCase):
    def setUp(self):
        self.root = User.objects.create_superuser("root", "r@x.test", "Clave-larga-2026")
        self.nacional = TablaTarifas.objects.get(nombre__contains="restablecido")

    def test_tablas_en_borrador_y_tarifas(self):
        titulos = [a["titulo"] for a in alarmas(date(2026, 12, 5))]
        self.assertTrue(any("está en borrador" in t for t in titulos))  # la carga inicial no está validada
        t = tarifas_para_facturar(date(2026, 12, 5))
        self.assertFalse(t["validada"])
        self.assertEqual({x["tarifa"] for x in t["iva"]}, {Decimal("0"), Decimal("5"), Decimal("19")})
        self.assertEqual({x["tarifa"] for x in t["inc"]}, {Decimal("4"), Decimal("8"), Decimal("16")})
        # Validada: deja de alarmar esa tabla
        TablaTarifas.objects.filter(alcance="NAL").update(estado="VAL")
        TablaTarifas.objects.filter(alcance="MUN").update(estado="VAL")
        titulos = [a["titulo"] for a in alarmas(date(2026, 12, 5))]
        self.assertFalse(any("está en borrador" in t for t in titulos))
        self.assertTrue(tarifas_para_facturar(date(2026, 12, 5))["validada"])

    def test_reforma_que_cambia_una_tarifa(self):
        TablaTarifas.objects.update(estado="VAL")
        # Llega una reforma: nueva versión en borrador que entra en 30 días con IVA de licores distinto
        nueva = nueva_version(self.nacional, date(2027, 1, 1), "IVA 2027", "Ley ficticia de prueba", uvt=55000)
        TarifaImpuesto.objects.create(tabla=nueva, impuesto="IVA", tarifa=Decimal("10"), nombre="Tarifa ficticia")
        self.assertEqual(nueva.tarifas_impuesto.count(), 7)  # copió las 6 y agregó una
        al = alarmas(date(2026, 12, 5))
        self.assertTrue(any("entra en vigencia el 01/01/2027" in a["titulo"] for a in al))
        n = NovedadNormativa.objects.create(titulo="Reforma ficticia", norma="Ley 1 de 2026", estado="APR",
                                            impuestos="IVA", vigencia_desde=date(2027, 1, 1))
        alta = [a for a in alarmas(date(2026, 12, 5)) if a.get("novedad") == n.id][0]
        self.assertEqual(alta["nivel"], "alta")
        n.tablas_actualizadas = True
        n.save()
        self.assertFalse(any(a.get("novedad") == n.id for a in alarmas(date(2026, 12, 5))))

    def test_api(self):
        op = P.cliente("root")
        self.assertTrue(op.get("/api/tributario/alarmas/").data["alarmas"])
        r = op.post("/api/tributario/novedades/", {"titulo": "Decreto ficticio", "norma": "Decreto 9 de 2026",
                                                   "impuestos": "Retención"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(op.patch(f"/api/tributario/novedades/{r.data['id']}/", {"estado": "DES"}, format="json").data["estado"], "DES")
        org = P.org()
        e = P.empresa(org, "900123456")
        P.usuario("aux", org, accesos=[(e, "AUX")])
        P.usuario("con", org, accesos=[(e, "CON")])
        self.assertEqual(P.cliente("aux", e).get("/api/tributario/alarmas/").data["alarmas"], [])
        self.assertTrue(P.cliente("con", e).get("/api/tributario/alarmas/").data["alarmas"])
        self.assertEqual(P.cliente("con", e).post("/api/tributario/novedades/", {}, format="json").status_code, 403)
        self.assertEqual(op.get("/api/tributario/tarifas/", {"fecha": "2026-12-05"}).data["iva"][2]["tarifa"], Decimal("19"))
