"""Cobro de la mensualidad por módulo y pago con llave Bre-B identificado en la conciliación (datos ficticios)."""
from datetime import date
from decimal import Decimal as D

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from cobros import servicios as S
from cobros.models import Cobro, ConfiguracionCobro
from config import pruebas as P
from empresas import modulos as M
from empresas import puc
from empresas.puc import crear_auxiliar


class CobrosTest(TestCase):
    def setUp(self):
        User.objects.create_superuser("root", "r@x.test", "Clave-larga-2026")
        self.k = P.cliente("root")
        self.k.put("/api/cobros/precios/", {"precios": [{"modulo": "POS", "valor_mensual": 120000},
                                                         {"modulo": "CONT", "valor_mensual": 180000}]}, format="json")
        self.org_a, self.org_b = P.org("Cliente A", "800000001"), P.org("Cliente B", "800000002")
        self.solo_pos = P.empresa(self.org_a, "900100200")
        M.quitar(self.solo_pos, list(M.activos(self.solo_pos)))
        M.agregar(self.solo_pos, ["POS"])
        self.todo = P.empresa(self.org_b, "900300400")
        M.quitar(self.todo, list(M.activos(self.todo)))
        M.agregar(self.todo, ["POS", "CONT", "NOM"])  # nómina sin precio: no se cobra
        P.usuario("adma", self.org_a, accesos=[(self.solo_pos, "CON")], admin_org=True)

    def test_cobro_por_modulo_valor_unico_y_reporte(self):
        creados = S.generar(date(2026, 12, 1))
        por_org = {c.organizacion_id: c for c in creados}
        a, b = por_org[self.org_a.id], por_org[self.org_b.id]
        self.assertEqual((a.valor_base, b.valor_base), (D(120000), D(300000)))
        self.assertNotEqual(a.valor_total, a.valor_base)  # lleva pesos de diferencia
        self.assertEqual(S.generar(date(2026, 12, 1)), [])  # no duplica
        cli = P.cliente("adma", self.solo_pos)
        d = cli.get("/api/cobros/mios/").data
        self.assertEqual((len(d["abiertos"]), d["abiertos"][0]["valor_total"]), (1, a.valor_total))
        r = cli.post(f"/api/cobros/{a.id}/reportar/", {"referencia": "Bre-B 05/12"}, format="json")
        self.assertEqual(r.data["estado"], "REP")
        self.assertEqual(cli.get("/api/cobros/").status_code, 403)
        self.assertEqual(self.k.get("/api/cobros/").data["reportados"], 1)

    def test_pago_identificado_en_el_extracto_de_kaizen(self):
        a = next(c for c in S.generar(date(2026, 12, 1)) if c.organizacion_id == self.org_a.id)
        kai = P.empresa(P.org("Kaizen BG", "901234567"), "901234567", programa="KAI")
        puc.aplicar(kai)
        banco = crear_auxiliar(kai, "111005", "Banco Kaizen")
        conf = ConfiguracionCobro.actual()
        conf.empresa_kaizen, conf.cuenta_bancos, conf.llave_breb = kai, banco, "@kaizenbg"
        conf.save()
        P.usuario("conk", kai.organizacion, accesos=[(kai, "CON")])
        csv = f"Fecha;Descripción;Valor;Saldo\n2026-12-03;TRANSF BRE-B CLIENTE;{a.valor_total};{a.valor_total}\n"
        r = P.cliente("conk", kai).post("/api/contabilidad/conciliacion/", {
            "archivo": SimpleUploadedFile("ext.csv", csv.encode()), "cuenta": banco.id, "desde": "2026-12-01", "hasta": "2026-12-31"},
            format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["mensualidades_pagadas"], 1)
        a.refresh_from_db()
        self.assertEqual((a.estado, a.pagado_en), (Cobro.Estado.PAGADO, date(2026, 12, 3)))

    def test_exentas_y_configuracion(self):
        r = self.k.put("/api/cobros/configuracion/", {"exentas": [self.org_b.id], "dia_corte": 40}, format="json")
        self.assertIn("dia_corte", r.data)
        self.k.put("/api/cobros/configuracion/", {"exentas": [self.org_b.id], "qr": "no-es-imagen"}, format="json")
        self.k.put("/api/cobros/configuracion/", {"exentas": [self.org_b.id]}, format="json")
        creados = S.generar(date(2027, 1, 1))
        self.assertEqual([c.organizacion_id for c in creados], [self.org_a.id])
        c = creados[0]
        self.assertEqual(self.k.patch(f"/api/cobros/{c.id}/", {"estado": "PAG"}, format="json").data["estado"], "PAG")
        self.assertIn("pagado", self.k.patch(f"/api/cobros/{c.id}/", {"estado": "ANU"}, format="json").data["error"])
