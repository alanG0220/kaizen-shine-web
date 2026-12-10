"""Conciliación bancaria con extracto (datos ficticios)."""
from datetime import date
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from contabilidad import servicios as S
from contabilidad.conciliacion import clasificar, leer
from contabilidad.models import Clase
from empresas import puc
from empresas.models import CuentaPUC
from empresas.puc import crear_auxiliar

CSV_TITULOS = """Extracto ficticio Banco Ejemplo
Cuenta;123-456
Fecha;Descripción;Referencia;Débitos;Créditos;Saldo
2026-11-03;CONSIGNACION CLIENTE;F-101;;1.500.000,00;11.500.000,00
2026-11-05;PAGO PROVEEDOR;CE-7;400.000,00;;11.100.000,00
2026-11-30;COMISION CUOTA MANEJO;;15.000,00;;11.085.000,00
2026-11-30;IVA COMISION;;2.850,00;;11.082.150,00
2026-11-30;GRAVAMEN MOVIMIENTOS FINANCIEROS 4X1000;;1.600,00;;11.080.550,00
2026-11-30;ABONO INTERESES AHORROS;;;3.200,00;11.083.750,00
"""

CSV_BANCOLOMBIA = "123456,0,20261103,,1500000.00,0,CONSIGNACION CLIENTE\n123456,0,20261105,,-400000.00,0,PAGO PROVEEDOR\n"


class ConciliacionTest(TestCase):
    def setUp(self):
        org = P.org()
        self.e = P.empresa(org, "900444555", programa="KAI")
        puc.aplicar(self.e)
        P.usuario("con", org, accesos=[(self.e, "CON")])
        self.c = P.cliente("con", self.e)
        self.banco = crear_auxiliar(self.e, "111005", "Banco Ejemplo cta 456")
        caja = CuentaPUC.objects.get(empresa=self.e, codigo="110505")
        cap = CuentaPUC.objects.filter(empresa=self.e, codigo__startswith="3105", movimiento=True).first()
        clientes = CuentaPUC.objects.get(empresa=self.e, codigo="130505")
        prov = CuentaPUC.objects.filter(empresa=self.e, codigo__startswith="2205", movimiento=True).first()
        L = S.Linea
        S.contabilizar(self.e, date(2026, 10, 1), Clase.SALDOS_INICIALES, [L(cuenta=self.banco, debito=D(10000000)), L(cuenta=cap, credito=D(10000000))], "Saldo")
        S.contabilizar(self.e, date(2026, 11, 2), Clase.MANUAL, [L(cuenta=self.banco, debito=D(1500000), documento="F-101"), L(cuenta=clientes, credito=D(1500000))], "Recaudo F-101")
        S.contabilizar(self.e, date(2026, 11, 5), Clase.MANUAL, [L(cuenta=prov, debito=D(400000)), L(cuenta=self.banco, credito=D(400000))], "Pago CE-7")
        S.contabilizar(self.e, date(2026, 11, 28), Clase.MANUAL, [L(cuenta=prov, debito=D(250000)), L(cuenta=self.banco, credito=D(250000))], "Cheque 88 no cobrado")
        self.caja = caja

    def subir(self, contenido, nombre="extracto.csv", **extra):
        datos = {"archivo": SimpleUploadedFile(nombre, contenido.encode("latin-1")), "cuenta": self.banco.id,
                 "desde": "2026-11-01", "hasta": "2026-11-30", **extra}
        return self.c.post("/api/contabilidad/conciliacion/", datos, format="multipart")

    def test_lectura_y_clasificacion(self):
        from io import BytesIO
        r = leer(BytesIO(CSV_TITULOS.encode("latin-1")))
        self.assertEqual((len(r.lineas), r.saldo_final), (6, D("11083750.00")))
        self.assertEqual(r.lineas[1][3], D("-400000.00"))
        r = leer(BytesIO(CSV_BANCOLOMBIA.encode()))
        self.assertEqual([x[3] for x in r.lineas], [D("1500000.00"), D("-400000.00")])
        self.assertEqual(clasificar("GRAVAMEN MOVIMIENTOS FINANCIEROS 4X1000", D(-1))[2], "511595")
        self.assertEqual(clasificar("IVA COMISION", D(-1))[2], "530505")
        self.assertEqual(clasificar("ABONO INTERESES AHORROS", D(1))[2], "421005")

    def test_conciliar_registrar_notas_y_cerrar(self):
        r = self.subir(CSV_TITULOS)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["lineas"], r.data["cruzadas"]), (6, 2))
        self.assertEqual(r.data["saldo_banco"], D("11083750.00"))
        self.assertEqual(r.data["saldo_libros"], D("10850000.00"))
        # cheque en tránsito y 4 notas del banco explican la diferencia
        self.assertEqual([p["valor"] for p in r.data["pendientes_libros"]], [D("-250000.00")])
        self.assertEqual(r.data["diferencia"], 0)
        pid = r.data["id"]
        partidas = [{"linea": p["id"], "cuenta": p["cuenta"]["id"]} for p in r.data["pendientes_banco"]]
        self.assertTrue(all(p["cuenta"] for p in r.data["pendientes_banco"]))
        r = self.c.post(f"/api/contabilidad/conciliacion/{pid}/notas/", {"partidas": partidas}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertTrue(r.data["comprobante"].startswith("NBA-"))
        self.assertEqual((r.data["pendientes_banco"], r.data["diferencia"]), ([], 0))
        self.assertEqual(r.data["saldo_libros"], D("10833750.00"))
        r = self.c.post(f"/api/contabilidad/conciliacion/{pid}/cerrar/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.c.get(f"/api/contabilidad/conciliacion/{pid}/").data["estado"], "CER")
        # diciembre: el cheque de noviembre se cobra y se cruza solo
        dic = "Fecha;Descripción;Valor;Saldo\n2026-12-04;CHEQUE PAGADO 88;-250000;10833750\n"
        r = self.c.post("/api/contabilidad/conciliacion/", {"archivo": SimpleUploadedFile("dic.csv", dic.encode()), "cuenta": self.banco.id,
                                                             "desde": "2026-12-01", "hasta": "2026-12-31"}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["cruzadas"], r.data["diferencia"], r.data["pendientes_libros"]), (1, 0, []))

    def test_cruce_manual_y_validaciones(self):
        r = self.subir(CSV_TITULOS)
        pid = r.data["id"]
        linea = r.data["conciliadas"][0]["id"]
        r = self.c.post(f"/api/contabilidad/conciliacion/{pid}/cruzar/", {"linea": linea, "movimiento": None}, format="json")
        self.assertEqual(len(r.data["conciliadas"]), 1)
        mov = r.data["pendientes_libros"][0]["id"]
        r = self.c.post(f"/api/contabilidad/conciliacion/{pid}/cruzar/", {"linea": linea, "movimiento": mov}, format="json")
        self.assertIn("no coinciden", r.data["error"])
        self.assertEqual(self.c.post(f"/api/contabilidad/conciliacion/{pid}/automatico/").data["conciliadas"].__len__(), 2)
        self.assertIn("Ya hay un extracto", self.subir(CSV_TITULOS).data["error"])
        self.assertIn("saldo final", self.c.post("/api/contabilidad/conciliacion/", {
            "archivo": SimpleUploadedFile("b.csv", CSV_BANCOLOMBIA.encode()), "cuenta": self.banco.id,
            "desde": "2026-11-01", "hasta": "2026-11-15"}, format="multipart").data["error"])
        r = self.c.post("/api/contabilidad/conciliacion/", {"archivo": SimpleUploadedFile("b.csv", CSV_TITULOS.encode("latin-1")),
                                                            "cuenta": self.caja.id, "desde": "2026-11-01", "hasta": "2026-11-30"}, format="multipart")
        self.assertIn("1110", r.data["error"])
