import io
import zipfile
from decimal import Decimal
from pathlib import Path

import openpyxl
from django.test import TestCase, override_settings

from config import pruebas as P

from documentos.importador import importar
from documentos.lector_ubl import ErrorLector, leer
from documentos.models import Documento

XML = (Path(__file__).parent / "datos" / "factura_ejemplo.xml").read_bytes()


def zip_con(*archivos):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for nombre, contenido in archivos:
            z.writestr(nombre, contenido)
    return buf.getvalue()


def listado(*filas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Reporte DIAN"])  # fila de título antes del encabezado
    ws.append(["Tipo de documento", "CUFE/CUDE", "Folio", "Prefijo", "Fecha Emisión", "NIT Emisor",
               "Nombre Emisor", "NIT Receptor", "IVA", "Total", "Estado", "Grupo"])
    for f in filas:
        ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def listado_completo(*filas):
    """Como el Excel actual de la DIAN: con INC, retenciones y forma de pago, y valores con formato."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Tipo de documento", "CUFE/CUDE", "Folio", "Prefijo", "Forma de Pago", "Fecha Emisión", "NIT Emisor",
               "Nombre Emisor", "NIT Receptor", "IVA", "INC", "Rete IVA", "Rete Renta", "Rete ICA", "Total", "Estado",
               "Grupo"])
    for f in filas:
        ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class ListadoCompletoTest(TestCase):
    def setUp(self):
        self.empresa = P.empresa(P.org(), "901000111", "Piloto")

    def test_totales_forma_de_pago_y_tipo(self):
        lst = listado_completo(
            ["Factura electrónica", "cufe-a", "10", "FE", "Crédito", "05-11-2026", "900555444", "PROVEEDOR FICTICIO SAS",
             "901000111", "19.000,00", "0", "0", "2.500,00", "0", "119.000,00", "Aprobado", "Recibido"],
            ["Nota crédito electrónica", "cufe-b", "2", "NC", "Contado", "06/11/2026", "1020304050", "PERSONA FICTICIA",
             "901000111", 0, 8000, 0, 0, 0, 108000, "Aprobado", "Recibido"],
        )
        r = importar(self.empresa, listado_bytes=lst)
        self.assertEqual((r.nuevos, r.avisos, r.pendientes_sin_xml), (2, [], 2))
        a = Documento.objects.get(cufe="cufe-a")
        self.assertEqual((a.tipo, a.forma_pago, str(a.fecha)), ("FC", "2", "2026-11-05"))
        self.assertEqual((a.subtotal, a.iva, a.inc, a.total, a.retenciones_informadas), (100000, 19000, 0, 119000, 2500))
        self.assertEqual((a.tercero.dv, a.tercero.tipo_persona), ("3", "1"))  # NIT de empresa: DV calculado
        b = Documento.objects.get(cufe="cufe-b")
        self.assertEqual((b.tipo, b.forma_pago, b.subtotal, b.inc), ("NC", "1", 100000, 8000))
        self.assertEqual(b.tercero.dv, "")  # cédula: no se inventa el DV
        # Volver a subir no duplica
        r = importar(self.empresa, listado_bytes=lst)
        self.assertEqual((r.nuevos, Documento.objects.filter(empresa=self.empresa).count()), (0, 2))


class LectorTest(TestCase):
    def test_lee_attached_document(self):
        f = leer(XML)
        self.assertEqual(f.tipo, "FC")
        self.assertEqual(f.cufe, "cufe-ejemplo-0001")
        self.assertEqual((f.prefijo, f.numero), ("FEV", "1234"))
        self.assertEqual((f.proveedor_nit, f.proveedor_dv), ("900123456", "7"))
        self.assertEqual(f.proveedor_responsabilidades, "O-13;O-23")
        self.assertEqual(f.proveedor_municipio, "11001")
        self.assertEqual((f.proveedor_ciiu, f.proveedor_tipo_persona), ("1011", "1"))
        self.assertEqual(f.iva, Decimal("19000.00"))
        self.assertEqual(f.retenciones_informadas, Decimal("2500.00"))
        self.assertEqual(f.total, Decimal("169000.00"))
        self.assertEqual(len(f.lineas), 2)
        self.assertEqual(f.lineas[0].tarifa_iva, Decimal("19.00"))
        self.assertEqual(f.lineas[1].iva, Decimal(0))
        self.assertEqual(f.avisos, [])

    def test_xml_invalido(self):
        with self.assertRaises(ErrorLector):
            leer(b"<no-cierra>")

    def test_no_resuelve_entidades_externas(self):
        malicioso = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><Invoice>&e;</Invoice>'
        f = None
        try:
            f = leer(malicioso)
        except ErrorLector:
            pass
        self.assertTrue(f is None or "root:" not in str(f.como_dict()))


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media")
class ImportadorTest(TestCase):
    def setUp(self):
        self.empresa = P.empresa(P.org(), "901000111", "Piloto SAS")

    def test_importa_y_es_idempotente(self):
        z = zip_con(("a.xml", XML))
        r1 = importar(self.empresa, zip_bytes=z)
        r2 = importar(self.empresa, zip_bytes=z)
        self.assertEqual((r1.nuevos, r2.nuevos, r2.repetidos), (1, 0, 1))
        self.assertEqual(Documento.objects.count(), 1)
        doc = Documento.objects.get()
        self.assertEqual(doc.lineas.count(), 2)
        self.assertEqual(doc.xml_original.read(), XML)  # original sin modificar
        t = doc.tercero  # proveedor creado completo desde el XML
        self.assertEqual((t.dv, t.ciiu, t.tipo_persona, t.responsabilidades, t.municipio, t.declarante),
                         ("7", "1011", "1", "O-13;O-23", "11001", True))
        self.assertTrue(t.ficha_completa)

    def test_completa_proveedor_existente_sin_pisar_datos(self):
        from terceros.models import Tercero

        Tercero.objects.create(nit="900123456", nombre="Nombre corregido a mano", ciiu="4711")
        importar(self.empresa, zip_bytes=zip_con(("a.xml", XML)))
        t = Tercero.objects.get(nit="900123456")
        self.assertEqual((t.nombre, t.ciiu), ("Nombre corregido a mano", "4711"))  # no pisa lo existente
        self.assertEqual(t.responsabilidades, "O-13;O-23")  # completa lo vacío

    def test_zip_dentro_de_zip(self):
        r = importar(self.empresa, zip_bytes=zip_con(("correo.zip", zip_con(("f.xml", XML)))))
        self.assertEqual(r.nuevos, 1)

    def test_cruce_con_listado(self):
        lst = listado(
            ["Factura electrónica", "cufe-ejemplo-0001", "1234", "FEV", "2026-11-05", "900123456",
             "DISTRIBUIDORA", "901000111", 19000, 169000, "Aprobado", "Recibido"],
            ["Factura electrónica", "cufe-sin-xml", "99", "ABC", "2026-11-06", "800999888",
             "OTRO PROVEEDOR", "901000111", 0, 50000, "Aprobado", "Recibido"],
            ["Factura electrónica", "cufe-emitida", "1", "V", "2026-11-06", "901000111",
             "PILOTO", "123", 0, 10, "Aprobado", "Emitido"],
        )
        r = importar(self.empresa, zip_bytes=zip_con(("a.xml", XML)), listado_bytes=lst)
        self.assertEqual(r.pendientes_sin_xml, 1)
        self.assertFalse(Documento.objects.filter(cufe="cufe-emitida").exists())
        pend = Documento.objects.get(cufe="cufe-sin-xml")
        # Solo en el listado: queda Importado con los totales del listado, listo para causarse a nivel de cuenta
        self.assertEqual((pend.estado, pend.tiene_xml, pend.total, pend.subtotal), ("IMP", False, 50000, 50000))
        self.assertEqual((pend.prefijo, pend.numero, str(pend.fecha)), ("ABC", "99", "2026-11-06"))
        # Llega el XML después: deja de estar pendiente
        self.assertTrue(Documento.objects.get(cufe="cufe-ejemplo-0001").en_listado_dian)


@override_settings(MEDIA_ROOT="/tmp/kaizen-test-media")
class AccesoApiTest(TestCase):
    def setUp(self):
        o = P.org()
        self.a = P.empresa(o, "901000111", "A")
        self.b = P.empresa(o, "2", "B", "WO")
        P.usuario("aux", o, accesos=[(self.a, "AUX")])

    def test_solo_ve_sus_empresas(self):
        r = P.cliente("aux").get("/api/yo/")
        self.assertEqual([e["razon_social"] for e in r.data["empresas"]], ["A"])
        self.assertEqual(r.data["empresas"][0]["rol"], "Auxiliar")

    def test_no_puede_cargar_en_empresa_ajena(self):
        r = P.cliente("aux", self.b).post("/api/documentos/cargar/", {"zip": io.BytesIO(zip_con(("a.xml", XML)))})
        self.assertEqual(r.status_code, 404)

    def test_carga_en_empresa_activa(self):
        r = P.cliente("aux", self.a).post("/api/documentos/cargar/", {"zip": io.BytesIO(zip_con(("a.xml", XML)))})
        self.assertEqual((r.status_code, r.data["nuevos"]), (200, 1))
        self.assertEqual(Documento.objects.get().empresa, self.a)

    def test_sin_empresa_activa_no_lista(self):
        self.assertEqual(P.cliente("aux").get("/api/documentos/").status_code, 400)

    def test_sin_token_no_entra(self):
        from rest_framework.test import APIClient

        self.assertEqual(APIClient().get("/api/documentos/").status_code, 401)
