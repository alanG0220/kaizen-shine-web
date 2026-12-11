"""Pruebas del libro contable con datos ficticios."""
import io
from datetime import date
from decimal import Decimal

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from contabilidad import origenes
from contabilidad import servicios as S
from contabilidad.models import Clase, Comprobante, Pendiente
from empresas.models import CuentaPUC
from terceros.models import Tercero

D = Decimal


def xlsx(filas, nombre="datos.xlsx"):
    wb = openpyxl.Workbook()
    for f in filas:
        wb.active.append(f)
    b = io.BytesIO()
    wb.save(b)
    return SimpleUploadedFile(nombre, b.getvalue())


class LibroTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", programa="KAI")
        c = lambda codigo, nombre, mov=True: CuentaPUC.objects.create(empresa=self.e, codigo=codigo, nombre=nombre, movimiento=mov)
        c("11", "Disponible", False)
        c("1105", "Caja", False)
        self.caja = c("110505", "Caja general")
        self.bancos = c("111005", "Bancos nacionales")
        self.capital = c("310505", "Capital autorizado")
        self.gasto = c("513505", "Aseo y vigilancia")
        self.prov = Tercero.objects.create(nit="800000001", nombre="Proveedor Prueba")

    def L(self, cuenta, d=0, c=0, **kw):
        return S.Linea(cuenta=cuenta, debito=D(d), credito=D(c), **kw)

    def test_contabiliza_con_consecutivo_y_valida(self):
        c1 = S.contabilizar(self.e, date(2027, 1, 5), Clase.MANUAL, [self.L(self.caja, 100), self.L(self.capital, c=100)], "Aporte")
        c2 = S.contabilizar(self.e, date(2027, 1, 6), Clase.MANUAL, [self.L(self.gasto, 30), self.L(self.caja, c=30)], "Aseo")
        self.assertEqual((c1.numero, c2.numero), (1, 2))
        with self.assertRaisesMessage(S.ErrorContable, "no cuadra"):
            S.contabilizar(self.e, date(2027, 1, 6), Clase.MANUAL, [self.L(self.gasto, 30), self.L(self.caja, c=20)], "x")
        padre = CuentaPUC.objects.get(empresa=self.e, codigo="1105")
        with self.assertRaisesMessage(S.ErrorContable, "no acepta movimiento"):
            S.contabilizar(self.e, date(2027, 1, 6), Clase.MANUAL, [self.L(padre, 30), self.L(self.caja, c=30)], "x")
        otra = P.empresa(self.org, "900333444", programa="KAI")
        ajena = CuentaPUC.objects.create(empresa=otra, codigo="110505", nombre="Caja")
        with self.assertRaisesMessage(S.ErrorContable, "no es de esta empresa"):
            S.contabilizar(self.e, date(2027, 1, 6), Clase.MANUAL, [self.L(ajena, 30), self.L(self.caja, c=30)], "x")

    def test_balance_de_prueba_y_auxiliar(self):
        S.contabilizar(self.e, date(2026, 12, 31), Clase.SALDOS_INICIALES, [self.L(self.caja, 1000), self.L(self.capital, c=1000)], "Inicial")
        S.contabilizar(self.e, date(2027, 1, 10), Clase.MANUAL,
                       [self.L(self.gasto, 200, tercero=self.prov), self.L(self.caja, c=200)], "Aseo enero")
        S.contabilizar(self.e, date(2027, 1, 20), Clase.MANUAL, [self.L(self.bancos, 500), self.L(self.caja, c=500)], "Consignación")
        filas, tot = S.balance_prueba(self.e, date(2027, 1, 1), date(2027, 1, 31), nivel=6)
        caja = next(f for f in filas if f["codigo"] == "110505")
        self.assertEqual((caja["saldo_anterior"], caja["debitos"], caja["creditos"], caja["saldo_final"]), (1000, 0, 700, 300))
        capital = next(f for f in filas if f["codigo"] == "310505")
        self.assertEqual((capital["naturaleza"], capital["saldo_final"]), ("C", 1000))
        self.assertEqual(tot["debitos"], tot["creditos"])
        grupos, _ = S.balance_prueba(self.e, date(2027, 1, 1), date(2027, 1, 31), nivel=2)
        disponible = next(f for f in grupos if f["codigo"] == "11")
        self.assertEqual((disponible["nombre"], disponible["saldo_final"]), ("Disponible", 800))
        inicial, movs, final = S.auxiliar(self.e, "1105", date(2027, 1, 1), date(2027, 1, 31))
        self.assertEqual((inicial, [m["saldo"] for m in movs], final), (1000, [800, 300], 300))
        _, movs, _ = S.auxiliar(self.e, "51", date(2027, 1, 1), date(2027, 1, 31), tercero=self.prov)
        self.assertEqual(movs[0]["nit"], "800000001")

    def test_anular_con_reverso_y_mes_cerrado(self):
        c = S.contabilizar(self.e, date(2027, 1, 10), Clase.MANUAL, [self.L(self.gasto, 200), self.L(self.caja, c=200)], "Aseo")
        reverso = S.anular(c, "Valor equivocado")
        c.refresh_from_db()
        self.assertEqual((c.estado, reverso.clase, reverso.anula_id), ("ANU", "ANU", c.id))
        filas, _ = S.balance_prueba(self.e, date(2027, 1, 1), date(2027, 1, 31), nivel=0)
        self.assertEqual([f for f in filas if f["saldo_final"]], [])
        with self.assertRaisesMessage(S.ErrorContable, "ya está anulado"):
            S.anular(c, "otra vez")
        S.cerrar_mes(self.e, 2027, 1, None)
        with self.assertRaisesMessage(S.ErrorContable, "está cerrado"):
            S.contabilizar(self.e, date(2027, 1, 15), Clase.MANUAL, [self.L(self.gasto, 1), self.L(self.caja, c=1)], "x")
        c3 = S.contabilizar(self.e, date(2027, 2, 1), Clase.MANUAL, [self.L(self.gasto, 1), self.L(self.caja, c=1)], "Febrero")
        with self.assertRaisesMessage(S.ErrorContable, "está cerrado"):
            S.anular(c3, "error", fecha=date(2027, 1, 31))

    def test_importar_plan_y_saldos(self):
        r = __import__("contabilidad.importar", fromlist=["x"])
        res = r.plan_de_cuentas(self.e, xlsx([["Código", "Nombre"], ["13", "Deudores"], ["1305", "Clientes"],
                                              ["130505", "Clientes nacionales"], ["220505", "Proveedores nacionales"]]))
        self.assertEqual(res["creadas"], 4)
        self.assertFalse(CuentaPUC.objects.get(empresa=self.e, codigo="1305").movimiento)
        self.assertTrue(CuentaPUC.objects.get(empresa=self.e, codigo="130505").movimiento)
        with self.assertRaisesMessage(S.ErrorContable, "no existe"):
            r.saldos_iniciales(self.e, xlsx([["130505", "999999999", 100, 0]]), date(2026, 12, 31))
        c = r.saldos_iniciales(self.e, xlsx([["Cuenta", "NIT", "Débito", "Crédito"], ["130505", "800000001", 700, None],
                                             ["110505", None, 300, 0], ["310505", "", 0, 1000]]), date(2026, 12, 31))
        self.assertEqual((c.clase, c.movimientos.count()), ("INI", 3))

    def test_pendiente_y_reintento(self):
        # Un módulo que no puede contabilizar deja pendiente sin frenar nada; al corregir, se reintenta.
        from nomina.models import MovimientoNomina, Periodo as PN

        pn = PN.objects.create(empresa=self.e, desde=date(2027, 1, 1), hasta=date(2027, 1, 31), estado="APR")
        sueldos = MovimientoNomina.objects.create(periodo=pn, concepto="SAL", descripcion="Sueldos", debito=1000)
        MovimientoNomina.objects.create(periodo=pn, concepto="SPP", cuenta=self.caja, descripcion="Neto", credito=1000)
        self.assertIsNone(origenes.publicar(f"nomina.periodo:{pn.pk}"))
        self.assertIn("Falta la cuenta", Pendiente.objects.get().error)
        sueldos.cuenta = self.gasto
        sueldos.save()
        self.assertEqual(origenes.reintentar(self.e), (1, 0))
        self.assertEqual(Comprobante.objects.get(origen=f"nomina.periodo:{pn.pk}").clase, "NOM")
        self.assertIsNone(origenes.publicar(f"nomina.periodo:{pn.pk}"))  # no se duplica
        self.assertEqual(Comprobante.objects.filter(origen=f"nomina.periodo:{pn.pk}").count(), 1)

    def test_empresa_que_exporta_no_contabiliza(self):
        siigo = P.empresa(self.org, "900555666", programa="SIIGO")
        from nomina.models import Periodo as PN

        pn = PN.objects.create(empresa=siigo, desde=date(2027, 1, 1), hasta=date(2027, 1, 31))
        self.assertIsNone(origenes.publicar(f"nomina.periodo:{pn.pk}"))
        self.assertFalse(Pendiente.objects.exists())


class ApiContabilidadTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", programa="KAI")
        self.caja = CuentaPUC.objects.create(empresa=self.e, codigo="110505", nombre="Caja")
        self.gasto = CuentaPUC.objects.create(empresa=self.e, codigo="513505", nombre="Aseo")
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        P.usuario("aux", self.org, accesos=[(self.e, "AUX")])
        self.conta, self.aux = P.cliente("conta", self.e), P.cliente("aux", self.e)

    def test_flujo(self):
        lineas = [{"cuenta": self.gasto.id, "debito": "50000"}, {"cuenta": self.caja.id, "credito": "50000"}]
        r = self.aux.post("/api/contabilidad/comprobantes/", {"fecha": "2027-01-10", "descripcion": "Aseo", "lineas": lineas}, format="json")
        self.assertEqual((r.status_code, r.data["numero"], r.data["debitos"]), (201, 1, D("50000")))
        self.assertEqual(self.aux.post(f"/api/contabilidad/comprobantes/{r.data['id']}/anular/", {"motivo": "x"}).status_code, 403)
        b = self.aux.get("/api/contabilidad/balance/?desde=2027-01-01&hasta=2027-01-31&nivel=0").data
        self.assertTrue(b["cuadra"])
        a = self.aux.get("/api/contabilidad/auxiliar/?cuenta=1105&desde=2027-01-01&hasta=2027-01-31").data
        self.assertEqual(a["saldo_final"], D("-50000"))
        r = self.conta.post("/api/contabilidad/periodos/", {"anio": 2027, "mes": 1}, format="json")
        self.assertIn("Caja con saldo negativo", str(r.data))  # auditoría estricta: no cierra con la caja en rojo
        ingreso = CuentaPUC.objects.create(empresa=self.e, codigo="414005", nombre="Ventas")
        self.aux.post("/api/contabilidad/comprobantes/", {"fecha": "2027-01-05", "descripcion": "Venta", "lineas": [
            {"cuenta": self.caja.id, "debito": "80000"}, {"cuenta": ingreso.id, "credito": "80000"}]}, format="json")
        self.assertEqual(self.conta.post("/api/contabilidad/periodos/", {"anio": 2027, "mes": 1}, format="json").data["cerrado"], True)
        r = self.aux.post("/api/contabilidad/comprobantes/", {"fecha": "2027-01-11", "descripcion": "x", "lineas": lineas}, format="json")
        self.assertIn("cerrado", r.data["error"])
        self.assertEqual(self.conta.post("/api/contabilidad/periodos/", {"anio": 2027, "mes": 1, "cerrar": False},
                                         format="json").status_code, 403)  # reabrir: solo el administrador

    def test_egreso_paga_al_proveedor_y_sale_de_la_cartera(self):
        prov = Tercero.objects.create(nit="900555444", nombre="Proveedor Ficticio SAS")
        cxp = CuentaPUC.objects.create(empresa=self.e, codigo="220505", nombre="Proveedores")
        causa = [{"cuenta": self.gasto.id, "debito": "80000"},
                 {"cuenta": cxp.id, "credito": "80000", "tercero": prov.id, "documento": "FE-9"}]
        self.aux.post("/api/contabilidad/comprobantes/", {"fecha": "2027-02-01", "descripcion": "Compra", "lineas": causa}, format="json")
        doc = self.aux.get("/api/contabilidad/cartera/?tipo=CXP&corte=2027-02-28").data["terceros"][0]["documentos"][0]
        self.assertEqual((doc["documento"], doc["cuenta"]["codigo"]), ("FE-9", "220505"))  # la cuenta para armar el egreso
        pago = [{"cuenta": cxp.id, "debito": "80000", "tercero": prov.id, "documento": "FE-9"},
                {"cuenta": self.gasto.id, "credito": "80000"}]
        r = self.aux.post("/api/contabilidad/comprobantes/", {"clase": "CE", "fecha": "2027-02-10", "descripcion": "Pago",
                                                              "lineas": pago}, format="json")
        self.assertIn("caja o bancos", r.data["error"])  # un egreso sin salida de caja o bancos no es egreso
        pago[1]["cuenta"] = self.caja.id
        r = self.aux.post("/api/contabilidad/comprobantes/", {"clase": "CE", "fecha": "2027-02-10", "descripcion": "Pago",
                                                              "lineas": pago}, format="json")
        self.assertEqual((r.status_code, r.data["clase"], r.data["numero"]), (201, "CE", 1))  # numeración propia
        self.assertEqual(self.aux.get("/api/contabilidad/cartera/?tipo=CXP&corte=2027-02-28").data["terceros"], [])

    def test_recibo_de_caja(self):
        cli = Tercero.objects.create(nit="900666777", nombre="Cliente Ficticio SAS")
        cxc = CuentaPUC.objects.create(empresa=self.e, codigo="130505", nombre="Clientes")
        r = self.aux.post("/api/contabilidad/comprobantes/", {"clase": "RC", "fecha": "2027-02-10", "descripcion": "Recaudo", "lineas": [
            {"cuenta": self.caja.id, "debito": "30000"}, {"cuenta": cxc.id, "credito": "30000", "tercero": cli.id, "documento": "FV-1"}]},
            format="json")
        self.assertEqual((r.status_code, r.data["clase"]), (201, "RC"))
        r = self.aux.post("/api/contabilidad/comprobantes/", {"clase": "RC", "fecha": "2027-02-10", "descripcion": "x", "lineas": [
            {"cuenta": self.caja.id, "credito": "30000"}, {"cuenta": cxc.id, "debito": "30000"}]}, format="json")
        self.assertIn("débito a una cuenta de caja", r.data["error"])

    def test_aislamiento(self):
        otra = P.empresa(self.org, "900333444", programa="KAI")
        ajena = CuentaPUC.objects.create(empresa=otra, codigo="110505", nombre="Caja")
        r = self.conta.post("/api/contabilidad/comprobantes/", {"fecha": "2027-01-10", "descripcion": "x", "lineas": [
            {"cuenta": ajena.id, "debito": "1"}, {"cuenta": self.caja.id, "credito": "1"}]}, format="json")
        self.assertIn("no es de esta empresa", r.data["error"])
        c = S.contabilizar(otra, date(2027, 1, 1), Clase.MANUAL, [S.Linea(cuenta=ajena, debito=D(1)),
                                                                   S.Linea(cuenta=CuentaPUC.objects.create(empresa=otra, codigo="310505", nombre="K"), credito=D(1))], "x")
        self.assertEqual(self.conta.get(f"/api/contabilidad/comprobantes/{c.id}/").status_code, 404)
        P.usuario("cli", cliente_de=self.e)
        self.assertEqual(P.cliente("cli", self.e).get("/api/contabilidad/balance/").status_code, 403)


class IntegracionNominaTest(TestCase):
    def test_nomina_aprobada_queda_en_el_libro(self):
        from nomina import liquidar as NL
        from empresas import puc
        from nomina.models import ConfiguracionNomina, Empleado, Periodo as PN

        org = P.org()
        e = P.empresa(org, "900111222", programa="KAI")
        puc.aplicar(e)
        ConfiguracionNomina.objects.update_or_create(empresa=e, defaults={"arl": "ARL Sura", "caja": "Comfenalco Cartagena"})
        Empleado.objects.create(empresa=e, documento="1", nombres="Ana", apellidos="Prueba", fecha_ingreso=date(2026, 1, 1),
                                salario=2000000, eps="Sanitas", fondo_pension="Porvenir",
                                fondo_cesantias="Porvenir")
        pn = PN.objects.create(empresa=e, desde=date(2026, 12, 1), hasta=date(2026, 12, 31))
        NL.liquidar(pn)
        NL.aprobar(pn, None)
        c = Comprobante.objects.get(origen=f"nomina.periodo:{pn.pk}")
        self.assertEqual((c.clase, c.fecha), ("NOM", date(2026, 12, 31)))
        _, tot = S.balance_prueba(e, date(2026, 12, 1), date(2026, 12, 31), nivel=0)
        self.assertEqual(tot["debitos"], tot["creditos"])
        self.assertGreater(tot["debitos"], 2000000)


class CarteraTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", programa="KAI")
        c = lambda codigo, nombre: CuentaPUC.objects.create(empresa=self.e, codigo=codigo, nombre=nombre)
        self.clientes, self.caja = c("130505", "Clientes nacionales"), c("110505", "Caja")
        self.ingreso, self.prov, self.gasto = c("414005", "Restaurante"), c("220501", "Proveedores"), c("513505", "Aseo")
        self.cli = Tercero.objects.create(nit="800000010", nombre="Cliente Ficticio")
        self.pro = Tercero.objects.create(nit="800000020", nombre="Proveedor Ficticio")
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])

    def L(self, cuenta, d=0, c=0, **kw):
        return S.Linea(cuenta=cuenta, debito=D(d), credito=D(c), **kw)

    def test_saldos_para_documento_cruce_y_cuentas_principales(self):
        S.contabilizar(self.e, date(2026, 11, 5), "MAN", [self.L(self.gasto, d=500), self.L(self.prov, c=500, tercero=self.pro,
                                                          documento="FE-616", vence=date(2026, 12, 26))], "Compra")
        S.contabilizar(self.e, date(2026, 11, 20), "MAN", [self.L(self.prov, d=200, tercero=self.pro, documento="FE-616"),
                                                           self.L(self.caja, c=200)], "Abono")
        c = P.cliente("conta", self.e)
        r = c.get("/api/contabilidad/saldos-cruce/", {"cuenta": self.prov.id, "tercero": self.pro.id, "corte": "2026-12-10"}).data
        self.assertEqual((r["tipo"], [(d["documento"], d["saldo"]) for d in r["documentos"]]), ("CXP", [("FE-616", D(300))]))
        self.assertEqual(c.get("/api/contabilidad/saldos-cruce/", {"cuenta": self.gasto.id}).data["tipo"], None)
        principal = CuentaPUC.objects.create(empresa=self.e, codigo="2205", nombre="Nacionales")
        nombres = [x["codigo"] for x in c.get("/api/contabilidad/cuentas/", {"q": "22", "movimiento": "1"}).data["cuentas"]]
        self.assertEqual(nombres, ["220501"])
        r = c.post("/api/contabilidad/comprobantes/", {"clase": "MAN", "fecha": "2026-12-10", "descripcion": "x", "lineas": [
            {"cuenta": principal.id, "debito": "1", "credito": "0"}, {"cuenta": self.caja.id, "debito": "0", "credito": "1"}]},
            format="json")
        self.assertIn("cuenta principal", str(r.data))

    def test_libro_auxiliar_rango_y_agrupaciones(self):
        rete = CuentaPUC.objects.create(empresa=self.e, codigo="236540", nombre="Compras")
        for dia, valor in ((5, 1000), (20, 2000)):
            S.contabilizar(self.e, date(2026, 11, dia), "MAN", [self.L(self.gasto, d=valor), self.L(rete, c=valor * 25 // 1000, tercero=self.pro),
                                                                self.L(self.prov, c=valor - valor * 25 // 1000, tercero=self.pro, documento=f"F{dia}")], "Compra")
        S.contabilizar(self.e, date(2026, 12, 2), "MAN", [self.L(self.gasto, d=500), self.L(self.prov, c=500, tercero=self.cli)], "Otra")
        r = S.libro_auxiliar(self.e, "22", "23", date(2026, 11, 1), date(2026, 12, 31))
        self.assertEqual([b["cuenta"] for b in r["cuentas"]], ["220501", "236540"])
        r = S.libro_auxiliar(self.e, "2205", "2205", date(2026, 11, 1), date(2026, 12, 31), "mes_tercero")
        filas = [(f["mes"], f["tercero"], f["credito"]) for f in r["cuentas"][0]["filas"]]
        self.assertEqual(filas, [("2026-11", "Proveedor Ficticio", D(2925)), ("2026-12", "Cliente Ficticio", D(500))])
        r = S.libro_auxiliar(self.e, "", "", date(2026, 11, 1), date(2026, 12, 31), "retenciones")
        self.assertEqual([(f["base"], f["tarifa"]) for f in r["cuentas"][0]["filas"]], [(D(1000), D("2.500")), (D(2000), D("2.500"))])
        x = P.cliente("conta", self.e).get("/api/contabilidad/libro-auxiliar/", {"cuenta_desde": "1", "cuenta_hasta": "96",
                                                                                 "desde": "2026-11-01", "formato": "xlsx"})
        self.assertEqual(x.status_code, 200)

    def test_pagos_programados_y_egreso(self):
        from contabilidad.models import PagoProgramado

        c = P.cliente("conta", self.e)
        r = c.post("/api/contabilidad/pagos-programados/", {"categoria": "ARR", "nombre": "Arriendo local", "tercero": self.pro.id,
                                                            "cuenta": self.gasto.id, "valor": "3000000", "frecuencia": "MEN",
                                                            "proximo": "2026-01-31"}, format="json")
        self.assertEqual((r.status_code, r.data["pagos"][0]["estado"]), (201, "VEN"))
        pago = PagoProgramado.objects.get()
        self.assertEqual(pago.siguiente(), date(2026, 2, 28))  # conserva el día y ajusta febrero
        r = c.post("/api/contabilidad/comprobantes/", {"clase": "CE", "fecha": "2026-02-01", "descripcion": "Pago arriendo",
                                                       "pago_programado": pago.id, "lineas": [
            {"cuenta": self.gasto.id, "tercero": self.pro.id, "debito": "3000000", "credito": "0"},
            {"cuenta": self.caja.id, "debito": "0", "credito": "3000000"}]}, format="json")
        self.assertEqual(r.status_code, 201)
        pago.refresh_from_db()
        self.assertEqual((pago.proximo, pago.ultimo_pago, pago.ultimo_comprobante_id), (date(2026, 2, 28), date(2026, 2, 1), r.data["id"]))
        c.patch(f"/api/contabilidad/pagos-programados/{pago.id}/", {"accion": "omitir"}, format="json")
        pago.refresh_from_db()
        self.assertEqual(pago.proximo, date(2026, 3, 28))
        r = c.post("/api/contabilidad/pagos-programados/", {"nombre": "x", "cuenta": CuentaPUC.objects.create(
            empresa=self.e, codigo="5135", nombre="Servicios").id, "proximo": "2026-01-01"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_archivo_plano_de_pagos(self):
        from contabilidad.models import FormatoArchivoPago

        c = P.cliente("conta", self.e)
        f = c.post("/api/contabilidad/formatos-pago/", {"plantilla": "ancho_fijo_base", "cuenta_origen": "123456789"}, format="json").data
        pagos = {"formato": f["id"], "fecha_pago": "2026-12-15",
                 "pagos": [{"tercero": self.pro.id, "valor": "1000.50", "referencia": "F1"},
                           {"tercero": self.pro.id, "valor": "500", "referencia": "F2"}]}
        r = c.post("/api/contabilidad/archivo-pago/", pagos, format="json")
        self.assertIn("Falta la cuenta bancaria de: Proveedor Ficticio", str(r.data))
        c.post("/api/contabilidad/cuentas-terceros/", {"tercero": self.pro.id, "banco": "BANCO FICTICIO", "codigo_banco": "1999",
                                                       "tipo": "AHO", "numero": "000-1234-56"}, format="json")
        r = c.post("/api/contabilidad/archivo-pago/", pagos, format="json")
        self.assertEqual(r.status_code, 200)
        lineas = r.content.decode("latin-1").split("\r\n")
        fmt = FormatoArchivoPago.objects.get()
        largo = lambda partes: sum(x["largo"] for x in partes)  # noqa: E731
        self.assertEqual((len(lineas[0]), len(lineas[1])), (largo(fmt.encabezado), largo(fmt.detalle)))
        self.assertIn("20261215", lineas[0])
        self.assertTrue(lineas[0].endswith("00000000123456789" + "27"))  # cuenta de la empresa (17) + código del banco para corriente
        self.assertIn("00000000000150050", lineas[1])  # 1.500,50 en centavos, un solo pago agrupado
        self.assertIn("00000000000123456" + "37", lineas[1])  # cuenta del proveedor (17, solo dígitos) + ahorros
        self.assertEqual(lineas[2], "")
        f2 = c.post("/api/contabilidad/formatos-pago/", {"plantilla": "generico_csv"}, format="json").data
        r = c.post("/api/contabilidad/archivo-pago/", {**pagos, "formato": f2["id"]}, format="json")
        self.assertEqual(r.content.decode("latin-1").split("\r\n")[1],
                         "800000020;PROVEEDOR FICTICIO;1999;AHORROS;000123456;1501;F1 F2;")

    def test_edades_y_abonos(self):
        S.contabilizar(self.e, date(2027, 1, 5), Clase.MANUAL, [
            self.L(self.clientes, 1000, tercero=self.cli, documento="FE-1", vence=date(2027, 2, 4)),
            self.L(self.ingreso, c=1000)], "Factura FE-1")
        S.contabilizar(self.e, date(2027, 1, 10), Clase.MANUAL, [
            self.L(self.clientes, 500, tercero=self.cli, documento="FE-2", vence=date(2027, 1, 20)),
            self.L(self.ingreso, c=500)], "Factura FE-2")
        S.contabilizar(self.e, date(2027, 2, 1), Clase.MANUAL, [  # abono parcial a FE-2
            self.L(self.caja, 200), self.L(self.clientes, c=200, tercero=self.cli, documento="FE-2")], "Recibo de caja")
        r = S.cartera(self.e, "CXC", date(2027, 3, 1))
        fila = r["terceros"][0]
        self.assertEqual((fila["nit"], fila["total"]), ("800000010", D("1300")))
        docs = {d["documento"]: d for d in fila["documentos"]}
        self.assertEqual((docs["FE-2"]["saldo"], docs["FE-2"]["dias_vencido"], docs["FE-2"]["edad"]), (D("300"), 40, "31 a 60"))
        self.assertEqual((docs["FE-1"]["dias_vencido"], docs["FE-1"]["edad"]), (25, "1 a 30"))
        self.assertEqual(r["totales"]["Por vencer"], D("0"))
        # Pagada del todo, sale de la cartera; al corte anterior a la factura no existe
        S.contabilizar(self.e, date(2027, 3, 2), Clase.MANUAL, [
            self.L(self.caja, 300), self.L(self.clientes, c=300, tercero=self.cli, documento="FE-2")], "Recibo")
        self.assertEqual([d["documento"] for d in S.cartera(self.e, "CXC", date(2027, 3, 31))["terceros"][0]["documentos"]], ["FE-1"])
        self.assertEqual(S.cartera(self.e, "CXC", date(2027, 1, 1))["terceros"], [])

    def test_proveedores_y_api(self):
        S.contabilizar(self.e, date(2027, 1, 5), Clase.MANUAL, [
            self.L(self.gasto, 800), self.L(self.prov, c=800, tercero=self.pro, documento="FC-77", vence=date(2027, 3, 5))], "Compra")
        conta = P.cliente("conta", self.e)
        r = conta.get("/api/contabilidad/cartera/?tipo=CXP&corte=2027-02-01").data
        self.assertEqual((r["total"], r["totales"]["Por vencer"], r["terceros"][0]["documentos"][0]["documento"]),
                         (D("800"), D("800"), "FC-77"))
        r = conta.post("/api/contabilidad/comprobantes/", {"fecha": "2027-02-10", "descripcion": "Egreso", "lineas": [
            {"cuenta": self.prov.id, "debito": "800", "tercero": self.pro.id, "documento": "FC-77"},
            {"cuenta": self.caja.id, "credito": "800"}]}, format="json")
        self.assertEqual(r.data["movimientos"][0]["documento"], "FC-77")
        self.assertEqual(conta.get("/api/contabilidad/cartera/?tipo=CXP&corte=2027-02-28").data["total"], D("0"))
        # La anulación conserva el documento: la deuda vuelve
        S.anular(Comprobante.objects.get(pk=r.data["id"]), "error")
        self.assertEqual(S.cartera(self.e, "CXP", date(2027, 2, 28))["total"], D("800"))
