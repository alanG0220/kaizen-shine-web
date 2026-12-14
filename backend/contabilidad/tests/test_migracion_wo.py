"""Migración desde World Office con un balance y un listado de terceros ficticios con el formato de WO."""
import io
from datetime import date
from decimal import Decimal as D

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from contabilidad.migracion_wo import debito_credito, leer_balance, leer_terceros, migrar
from contabilidad.models import Comprobante
from contabilidad.servicios import ErrorContable, balance_prueba
from empresas.models import CuentaPUC
from terceros.models import Tercero


def pdf_texto(lineas):
    """PDF de una o varias páginas con una línea de texto por renglón (como imprime WO)."""
    paginas = [lineas[i:i + 45] for i in range(0, len(lineas), 45)]
    objetos, kids = [], []
    for n, pagina in enumerate(paginas):
        flujo = "\n".join(f"BT /F1 8 Tf 30 {780 - 16 * j} Td ({t.replace('(', '[').replace(')', ']')}) Tj ET"
                          for j, t in enumerate(pagina)).encode("cp1252")
        kids.append(3 + 2 * n)
        objetos.append(("pagina", n, flujo))
    salida = bytearray(b"%PDF-1.4\n")
    cuerpo = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
              2: b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)}
    fuente = 3 + 2 * len(paginas)
    for _, n, flujo in objetos:
        cuerpo[3 + 2 * n] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                             b"/Resources << /Font << /F1 %d 0 R >> >> >>" % (4 + 2 * n, fuente))
        cuerpo[4 + 2 * n] = b"<< /Length %d >>\nstream\n" % len(flujo) + flujo + b"\nendstream"
    cuerpo[fuente] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    pos = {}
    for i in sorted(cuerpo):
        pos[i] = len(salida)
        salida += b"%d 0 obj\n" % i + cuerpo[i] + b"\nendobj\n"
    xref = len(salida)
    salida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(cuerpo) + 1) + b"".join(b"%010d 00000 n \n" % pos[i] for i in sorted(cuerpo))
    salida += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(cuerpo) + 1, xref)
    return bytes(salida)


ENCABEZADO = ["RESTAURANTE FICTICIO SAS # # # #", "NIT 900111222-5 # # # #",
              "Balance de Prueba entre el 01/01/2026 y el 30/11/2026", "Código Nombre Cuenta Saldo Inicial Débitos Créditos Saldo Final"]


def balance_ficticio():
    lineas = ENCABEZADO + [
        "1 ACTIVO", "11 DISPONIBLE", "1105 CAJA", "110505 CAJA GENERAL 100.000,00 500.000,00 200.000,00 400.000,00",
        "#Total para CAJA 100.000,00 500.000,00 200.000,00 400.000,00",
        "13 DEUDORES", "1305 CLIENTES", "130505 NACIONALES",
        "CLIENTE UNO SAS 0,00 300.000,00 100.000,00 200.000,00",
        "PASARELA DE PAGOS FICTICIA SOCIEDAD POR ACCIONES SIM 0,00 0,00 50.000,00 -50.000,00",  # cortado por WO
        "Fecha y Hora de Impresión: 04/12/2026 1:23:30 p. m. Página 1 de 2",
    ] + ENCABEZADO + [
        "2 PASIVO", "22 PROVEEDORES", "2205 NACIONALES", "220501 PROVEEDORES NACIONALES",
        "90 GRADOS DISTRIBUCIONES SAS 0,00 100.000,00 350.000,00 250.000,00",  # empieza por número: no es cuenta
        "3 PATRIMONIO", "31 CAPITAL SOCIAL", "3105 CAPITAL SUSCRITO Y PAGADO", "310505 CAPITAL AUTORIZADO 0,00 0,00 100.000,00 100.000,00",
        "4 INGRESOS", "41 OPERACIONALES", "4140 HOTELES Y RESTAURANTES", "414005 RESTAURANTE 0,00 0,00 900.000,00 900.000,00",
        "5 GASTOS", "51 ADMINISTRACION", "5135 SERVICIOS", "513505 ASEO 0,00 700.000,00 0,00 700.000,00",
        "Total Debitos y Creditos 1.600.000,00 1.700.000,00",
    ]
    return pdf_texto(lineas)


def terceros_ficticios():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["RESTAURANTE FICTICIO SAS"])
    ws.append(["Listado de Terceros con Direcciones"])
    ws.append(["Clasificacion1", "Clasificacion2", "Nombre", "Identificacion", "Dirección", "Teléfonos", "Ciudad"])
    ws.append([None, None, "CLIENTE UNO SAS", "NIT 900000101 7", "CL 1 # 2-3", "3000000000", "Cartagena"])
    ws.append([None, None, "PASARELA DE PAGOS FICTICIA SOCIEDAD POR ACCIONES SIMPLIFICADA", "NIT 900000202 1", None, "0", None])
    ws.append([None, None, "90 GRADOS DISTRIBUCIONES SAS", "NIT 900000303 5", None, "0", "Bogota D.C."])
    ws.append([None, None, "90 GRADOS DISTRIBUCIONES SAS", "NIT 900000303 5", "OTRA SEDE", "0", None])  # repetido en WO
    ws.append([None, None, "PERSONA NATURAL PRUEBA", "CC 1000000001", None, "0", None])
    buf = io.BytesIO()
    wb.save(buf)
    return SimpleUploadedFile("TERCEROS.xlsx", buf.getvalue())


class LecturaWOTest(TestCase):
    def test_balance_y_terceros(self):
        b = leer_balance(balance_ficticio())
        self.assertEqual((b.nit, b.desde, b.hasta), ("900111222", "01/01/2026", "30/11/2026"))
        self.assertNotIn("90", b.cuentas)
        self.assertEqual([(s.cuenta, s.tercero, s.final) for s in b.saldos if s.cuenta == "220501"],
                         [("220501", "90 GRADOS DISTRIBUCIONES SAS", D("250000"))])
        self.assertEqual((b.total_debitos, sum(s.debitos for s in b.saldos)), (D("1600000"), D("1600000")))
        t = leer_terceros(terceros_ficticios())
        self.assertEqual([x["nit"] for x in t], ["900000101", "900000202", "900000303", "1000000001"])
        self.assertEqual((t[0]["dv"], t[0]["municipio"], t[3]["tipo_documento"]), ("7", "13001", "CC"))

    def test_naturaleza(self):
        self.assertEqual(debito_credito("130505", D("-50")), (D("0"), D("50")))
        self.assertEqual(debito_credito("220501", D("250")), (D("0"), D("250")))


class MigracionWOTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900111222", programa="KAI")
        P.usuario("conta", self.org, accesos=[(self.e, "CON")])
        self.conta = P.cliente("conta", self.e)

    def test_vista_previa_y_registro(self):
        r = migrar(self.e, terceros_ficticios(), balance_ficticio(), date(2026, 11, 30))
        self.assertEqual((r["errores"], r["registrado"], r["terceros_nuevos"]), ([], None, 4))
        self.assertEqual(r["total_debitos"], r["total_creditos"])
        self.assertFalse(Tercero.objects.exists())  # la vista previa no guarda nada
        Tercero.objects.create(nit="900000101", nombre="Cliente Uno", direccion="")  # ya existía en el catálogo global
        r = migrar(self.e, terceros_ficticios(), balance_ficticio(), date(2026, 11, 30), registrar=True)
        comp = Comprobante.objects.get(pk=r["registrado"]["id"])
        self.assertEqual(comp.clase, "INI")
        self.assertEqual(Tercero.objects.get(nit="900000101").nombre, "Cliente Uno")  # no se pisa el nombre
        self.assertEqual(Tercero.objects.get(nit="900000101").direccion, "CL 1 # 2-3")  # se completa lo vacío
        self.assertTrue(CuentaPUC.objects.get(empresa=self.e, codigo="130505").movimiento)
        self.assertFalse(CuentaPUC.objects.get(empresa=self.e, codigo="1305").movimiento)
        filas, totales = balance_prueba(self.e, date(2026, 11, 30), date(2026, 11, 30), nivel=1)
        self.assertEqual({f["codigo"]: f["saldo_final"] for f in filas},
                         {"1": D("550000"), "2": D("250000"), "3": D("100000"), "4": D("900000"), "5": D("700000")})
        self.assertEqual(totales["debitos"], totales["creditos"])
        pasarela = comp.movimientos.get(tercero__nit="900000202")
        self.assertEqual((pasarela.debito, pasarela.credito), (D("0"), D("50000")))  # saldo contrario en clientes
        with self.assertRaises(ErrorContable):  # no se migra dos veces a la misma fecha
            migrar(self.e, terceros_ficticios(), balance_ficticio(), date(2026, 11, 30), registrar=True)

    def test_tercero_faltante_y_nit_distinto(self):
        otra = P.empresa(self.org, "900999888", programa="KAI")
        r = migrar(otra, None, balance_ficticio(), date(2026, 11, 30))
        self.assertTrue(any("NIT 900111222" in x for x in r["errores"]))
        self.assertTrue(any("CLIENTE UNO SAS" in x for x in r["errores"]))
        with self.assertRaises(ErrorContable):
            migrar(otra, None, balance_ficticio(), date(2026, 11, 30), registrar=True)

    def test_api(self):
        datos = {"fecha": "2026-11-30", "terceros": terceros_ficticios(),
                 "balance": SimpleUploadedFile("balance.pdf", balance_ficticio())}
        r = self.conta.post("/api/contabilidad/migrar-wo/", datos, format="multipart")
        self.assertEqual((r.status_code, r.data["cuentas_movimiento"]), (200, 6))
        datos = {"fecha": "2026-11-30", "registrar": "1", "terceros": terceros_ficticios(),
                 "balance": SimpleUploadedFile("balance.pdf", balance_ficticio())}
        r = self.conta.post("/api/contabilidad/migrar-wo/", datos, format="multipart")
        self.assertEqual((r.status_code, r.data["registrado"]["numero"]), (201, 1))
        r = self.conta.post("/api/contabilidad/migrar-wo/", {"fecha": "2026-11-30"}, format="multipart")
        self.assertIn("PDF", r.data["error"])


class NombresYFormatosTest(TestCase):
    def test_nombre_en_otro_orden_y_cortado(self):
        from contabilidad.migracion_wo import _buscar, normalizar

        lst = [{"nit": "1", "nombre": "DIANA MARCELA AGUIRRE SILVA"}, {"nit": "2", "nombre": "WILSON CARDONA VAQUERO"},
               {"nit": "3", "nombre": "DEISY CAMILA CARDONA VAQUERO"}, {"nit": "4", "nombre": "PROVEEDOR FICTICIO S.A.S."}]
        pn = {normalizar(t["nombre"]): t for t in lst}
        casos = {"AGUIRRE SILVA DIANA MARCELA": "1", "CARDONA VAQUERO WILSON": "2", "PROVEEDOR FICTICIO SAS": "4",
                 "CARDONA VAQUERO": None,  # ambiguo: dos personas
                 "CARDONA VAQUERO DEISY CAM": "3"}  # cortado por WO
        for nombre, nit in casos.items():
            r = _buscar(pn, nombre)
            self.assertEqual(r and r["nit"], nit, nombre)

    def test_exportacion_de_direcciones_y_plantilla_kaizen(self):
        import io

        import openpyxl

        from contabilidad.migracion_wo import leer_terceros

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["IdTerceroDireccion", "IdTipoIdentificacion", "Identificacion", "DV", "Pertenece A", "Tipo de Dirección",
                   "Dirección", "Principal", "Codigo Postal", "Teléfono1", "Teléfono2", "Movil1", "Movil2", "EMail", "EMail 2",
                   "EMail 3", "Apartado Aéreo", "Ciudad"])
        ws.append([2, "NIT", "900555444", "3", "PROVEEDOR  FICTICIO SAS", "Otra", "CL 2", 0, "", "601", None, None, None, "", "", "", "", "Medellín"])
        ws.append([1, "NIT", "900555444", "3", "PROVEEDOR  FICTICIO SAS", "Empresa", "CL 1", -1, "", "601", None, "300", None, "", "", "", "", "Bogota D.C."])
        ws.append([3, "CC", "1020304050", "", "PERSONA FICTICIA", "Empresa", "KR 3", -1, "", "602", None, None, None, "", "", "", "", "Cota"])
        b = io.BytesIO(); wb.save(b); b.seek(0)
        t = leer_terceros(b)
        self.assertEqual([(x["nit"], x["dv"], x["tipo_documento"], x["nombre"], x["direccion"], x["telefono"], x["municipio"]) for x in t],
                         [("900555444", "3", "NIT", "PROVEEDOR FICTICIO SAS", "CL 1", "300", "11001"),
                          ("1020304050", "", "CC", "PERSONA FICTICIA", "KR 3", "602", "25214")])
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["NIT", "DV", "Nombre", "Tipo persona", "Dirección", "Municipio (código DANE)", "Teléfono", "Correo"])
        ws.append(["900555444", "3", "PROVEEDOR FICTICIO SAS", "Jurídica", "CL 1", "13001", "601", ""])
        b = io.BytesIO(); wb.save(b); b.seek(0)
        self.assertEqual(leer_terceros(b)[0]["municipio"], "13001")


class MigracionPorAnioTest(TestCase):
    def setUp(self):
        MigracionWOTest.setUp(self)

    def test_saldo_inicial_del_anio_anterior_y_movimiento(self):
        """Balance del 1 de enero al corte con saldo inicial que cuadra: dos comprobantes y comparativo con 2025."""
        lineas = ENCABEZADO + [
            "1 ACTIVO", "11 DISPONIBLE", "1105 CAJA", "110505 CAJA GENERAL 100.000,00 500.000,00 200.000,00 400.000,00",
            "3 PATRIMONIO", "31 CAPITAL SOCIAL", "3105 CAPITAL SUSCRITO Y PAGADO",
            "310505 CAPITAL AUTORIZADO 100.000,00 0,00 0,00 100.000,00",
            "4 INGRESOS", "41 OPERACIONALES", "4140 HOTELES Y RESTAURANTES", "414005 RESTAURANTE 0,00 0,00 500.000,00 500.000,00",
            "5 GASTOS", "51 ADMINISTRACION", "5135 SERVICIOS", "513505 ASEO 0,00 200.000,00 0,00 200.000,00",
            "Total Debitos y Creditos 700.000,00 700.000,00",
        ]
        r = migrar(self.e, None, pdf_texto(lineas), date(2026, 11, 30), registrar=True)
        ini = Comprobante.objects.get(pk=r["registrado_inicial"]["id"])
        mov = Comprobante.objects.get(pk=r["registrado"]["id"])
        self.assertEqual((ini.fecha, mov.fecha), (date(2025, 12, 31), date(2026, 11, 30)))
        filas, _ = balance_prueba(self.e, date(2026, 1, 1), date(2026, 11, 30), nivel=1)
        caja = {f["codigo"]: (f["saldo_anterior"], f["saldo_final"]) for f in filas}["1"]
        self.assertEqual(caja, (D("100000"), D("400000")))
        from contabilidad import estados as EF

        e = EF.estados(self.e, date(2026, 11, 30))
        self.assertEqual(e["situacion_anterior"]["totales"]["activo"], D("100000"))
        self.assertEqual(e["resultados"]["utilidades"]["neta"], D("300000"))
        # una segunda migración no duplica saldos
        r = migrar(self.e, None, pdf_texto(lineas), date(2026, 11, 30))
        self.assertTrue(any("Ya hay saldos migrados" in x for x in r["errores"]))

    def test_rango_de_cuentas_en_balance_y_libros(self):
        from contabilidad import libros as Lb
        from contabilidad.servicios import en_rango

        self.assertTrue(en_rango("110505", "1105", "1120") and en_rango("112005", "1105", "1120"))
        self.assertFalse(en_rango("130505", "1105", "1120") or en_rango("4135", "5", ""))
        lineas = ENCABEZADO + [
            "1 ACTIVO", "11 DISPONIBLE", "1105 CAJA", "110505 CAJA GENERAL 0,00 500.000,00 0,00 500.000,00",
            "4 INGRESOS", "41 OPERACIONALES", "4140 HOTELES Y RESTAURANTES", "414005 RESTAURANTE 0,00 0,00 500.000,00 500.000,00",
            "Total Debitos y Creditos 500.000,00 500.000,00",
        ]
        migrar(self.e, None, pdf_texto(lineas), date(2026, 11, 30), registrar=True)
        filas, _ = balance_prueba(self.e, date(2026, 1, 1), date(2026, 11, 30), nivel=4, cuenta_desde="4", cuenta_hasta="4")
        self.assertEqual([f["codigo"] for f in filas], ["4140"])
        r = self.conta.get("/api/contabilidad/libros/mayor/", {"anio": 2026, "cuenta_desde": "1", "cuenta_hasta": "1"}).data
        self.assertEqual([c["cuenta"] for c in r["cuentas"]], ["1105"])
        d = Lb.auxiliar_agrupado(self.e, "", date(2026, 1, 1), date(2026, 12, 31), "mes", None, "41", "41")
        self.assertEqual({f["cuenta"] for f in d["filas"]}, {"414005"})
