"""Migración desde el libro auxiliar de World Office con datos ficticios en su formato."""
from datetime import date
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from contabilidad.migracion_wo_auxiliar import leer_auxiliar, migrar_auxiliar
from contabilidad.models import Clase, Comprobante
from contabilidad.servicios import ErrorContable, balance_prueba
from contabilidad.tests.test_migracion_wo import pdf_texto
from terceros.models import Tercero

ENC = ["Libro Auxiliar entre el 01/01/2026 y el 31/03/2026", "RESTAURANTE FICTICIO SAS", "NIT 900111222-5",
       "Tercero Fecha Nota Cheque Doc. # Débitos Créditos Saldo"]
CLI, PRO = "CLIENTE UNO FICTICIO SOCIEDAD POR AC", "PROVEEDOR DOS SAS"  # WO corta los nombres largos


def auxiliar(completo=True):
    l = ENC + [
        "110505 CAJA GENERAL",
        "31/12/2025 SALDO INICIAL 100.000,00 0,00 100.000,00",
        f"{CLI} 15/01/2026 canc fac 1 (VS) rc ENE26 1 119.000,00 0,00 219.000,00",
        f"{PRO} 20/02/2026 PAGO ASEO (VS) CE 7 0,00 50.000,00 169.000,00",
        "Total para 110505 CAJA GENERAL 219.000,00 50.000,00 169.000,00",
        "130505 CLIENTES NACIONALES",
        f"{CLI} 10/01/2026 FACT VA 1 (VS) FV VA 1 119.000,00 0,00 119.000,00",
        f"{CLI} 15/01/2026 canc fac 1 (VS) rc ENE26 1 0,00 119.000,00 0,00",
        "Total para 130505 CLIENTES NACIONALES 119.000,00 119.000,00 0,00",
        "Fecha y Hora de Impresión: 11/12/2026 5:40:18 p. m. Página 1 de 2",
    ]
    if completo:
        l += ["Tercero Fecha Nota Cheque Doc. # Débitos Créditos Saldo",
              "240805 IVA GENERADO",
              f"{CLI} 10/01/2026 FACT VA 1 (VS) FV VA 1 0,00 19.000,00 -19.000,00",
              "Total para 240805 IVA GENERADO 0,00 19.000,00 -19.000,00",
              "310505 CAPITAL AUTORIZADO",
              "31/12/2025 SALDO INICIAL 0,00 100.000,00 -100.000,00",
              "Total para 310505 CAPITAL AUTORIZADO 0,00 100.000,00 -100.000,00",
              "413505 RESTAURANTE",
              f"{CLI} 10/01/2026 FACT VA 1 (VS) FV VA 1 0,00 100.000,00 -100.000,00",
              "Total para 413505 RESTAURANTE 0,00 100.000,00 -100.000,00",
              "519595 OTROS GASTOS DIVERSOS",
              f"{PRO} 20/02/2026 PAGO ASEO (VS) CE 7 50.000,00 0,00 50.000,00",
              "Total para 519595 OTROS GASTOS DIVERSOS 50.000,00 0,00 50.000,00",
              " Total Movimientos Débito y Crédito 288.000,00 288.000,00"]
    else:
        l += [" Total Movimientos Débito y Crédito 119.000,00 169.000,00"]
    return pdf_texto(l)


class MigracionAuxiliarTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", programa="KAI")
        Tercero.objects.create(nit="800000001", nombre="Cliente Uno Ficticio Sociedad por Acciones Simplificada")
        Tercero.objects.create(nit="800000002", nombre="Proveedor Dos S.A.S.")

    def test_lectura(self):
        a = leer_auxiliar(auxiliar())
        self.assertEqual((a.empresa, a.nit, a.desde, a.hasta), ("RESTAURANTE FICTICIO SAS", "900111222", date(2026, 1, 1), date(2026, 3, 31)))
        self.assertEqual((len(a.cuentas), len(a.movimientos), a.no_leidas), (6, 7, []))
        m = a.movimientos[0]
        self.assertEqual((m.nota, m.documento, m.numero, m.debito), ("canc fac 1", "rc ENE26", "1", D("119000")))

    def test_vista_previa_y_registro(self):
        r = migrar_auxiliar(self.e, None, auxiliar())
        self.assertEqual(r["errores"], [])
        self.assertEqual((r["comprobantes"], r["terceros_sin_identificar"], r["saldo_inicial_al"]), (3, 0, date(2025, 12, 31)))
        self.assertEqual([x["mes"] for x in r["por_mes"]], ["2026-01", "2026-02"])
        r = migrar_auxiliar(self.e, None, auxiliar(), registrar=True)
        self.assertEqual(r["registrado"], {"comprobantes": 4})
        fv = Comprobante.objects.get(empresa=self.e, origen__contains="FV VA-1")
        self.assertEqual((fv.clase, fv.fecha, fv.descripcion), (Clase.FACTURACION, date(2026, 1, 10), "WO FV VA-1 · FACT VA 1"))
        self.assertEqual({m.tercero.nit for m in fv.movimientos.all()}, {"800000001"})
        self.assertEqual(Comprobante.objects.get(empresa=self.e, origen__contains="RC ENE26-1").clase, Clase.RECIBO)
        filas = {f["codigo"]: f for f in balance_prueba(self.e, date(2026, 1, 1), date(2026, 1, 31), nivel=6)[0]}
        self.assertEqual(filas["110505"]["saldo_final"], D("219000"))  # mes a mes: enero sin el pago de febrero
        with self.assertRaises(ErrorContable):  # no se migra dos veces
            migrar_auxiliar(self.e, None, auxiliar(), registrar=True)

    def test_libro_incompleto_no_se_registra(self):
        r = migrar_auxiliar(self.e, None, auxiliar(completo=False))
        self.assertTrue(any("no cuadran" in x for x in r["errores"]))
        with self.assertRaises(ErrorContable):
            migrar_auxiliar(self.e, None, auxiliar(completo=False), registrar=True)

    def test_api(self):
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        c = P.cliente("conta", self.e)
        r = c.post("/api/contabilidad/migrar-wo-auxiliar/", {"auxiliar": SimpleUploadedFile("aux.pdf", auxiliar(), "application/pdf")})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["comprobantes"], 3)
        r = c.post("/api/contabilidad/migrar-wo-auxiliar/", {"auxiliar": SimpleUploadedFile("aux.pdf", auxiliar(), "application/pdf"),
                                                              "registrar": "1"})
        self.assertEqual(r.status_code, 201, r.content)
