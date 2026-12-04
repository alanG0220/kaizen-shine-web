"""Lectura del RUT en PDF. El PDF se arma aquí con datos ficticios y la misma disposición del
formulario 001 de la DIAN (etiquetas en letra de 6 puntos, valores en 7-8 puntos, títulos en negrilla)."""

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from empresas.models import Empresa, Organizacion
from empresas.rut import RutIlegible, leer

ALTO = 792


def _pdf(textos):
    """PDF mínimo de una página con (x, top, tamaño, negrilla, texto)."""
    def escapar(t):
        return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    flujo = []
    for x, top, tam, negrilla, texto in textos:
        y = ALTO - top - tam * 0.75
        flujo.append(f"BT /{'F2' if negrilla else 'F1'} {tam} Tf {x} {y:.1f} Td ({escapar(texto)}) Tj ET")
    contenido = "\n".join(flujo).encode("cp1252")
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(contenido) + contenido + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
    ]
    salida = bytearray(b"%PDF-1.4\n")
    posiciones = []
    for i, obj in enumerate(objetos, 1):
        posiciones.append(len(salida))
        salida += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(salida)
    salida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
    salida += b"".join(b"%010d 00000 n \n" % p for p in posiciones)
    salida += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, xref)
    return bytes(salida)


def _cuadricula(x, top, digitos, paso=11):
    return [(x + i * paso, top, 8, False, d) for i, d in enumerate(digitos)]


def rut_ficticio(nit="900123456", dv="8", razon="COMERCIALIZADORA DE PRUEBA SAS", responsabilidades=("05", "07", "48", "52")):
    t = [
        (28, 40, 7, True, "Formulario del Registro Único Tributario"),
        (28, 171, 6, False, "5."), (34, 171, 6, False, "Número de Identificación Tributaria (NIT)"),
        (185, 171, 6, False, "6."), (192, 171, 6, False, "DV"),
        *_cuadricula(86, 182, nit, paso=11.6), (192, 182, 8, False, dv),
        (28, 206, 6, False, "24."), (38, 206, 6, False, "Tipo de contribuyente"),
        (27, 217, 7, False, "Persona jurídica"),
        (28, 279, 6, False, "35."), (38, 279, 6, False, "Razón social"),
        (27, 288, 8, False, razon),
        (28, 303, 6, False, "36."), (38, 303, 6, False, "Nombre comercial"),
        (290, 326, 7, True, "UBICACIÓN"),
        (28, 339, 6, False, "38."), (38, 339, 6, False, "País"),
        (200, 340, 6, False, "39."), (211, 340, 6, False, "Departamento"),
        (392, 339, 6, False, "40."), (403, 339, 6, False, "Ciudad/Municipio"),
        (27, 349, 7, False, "COLOMBIA"), *_cuadricula(168, 348, "169", paso=10.5),
        (201, 349, 7, False, "Antioquia"), *_cuadricula(371, 348, "05", paso=10),
        (393, 349, 7, False, "Medellín"), *_cuadricula(564, 348, "001", paso=10.5),
        (28, 363, 6, False, "41."), (38, 363, 6, False, "Dirección principal"),
        (27, 373, 8, False, "CL 10 # 20-30 OF 401"),
        (28, 387, 6, False, "42."), (38, 387, 6, False, "Correo electrónico"),
        (106, 384, 8, False, "CONTACTO@PRUEBA.TEST"),
        (202, 399, 6, False, "44."), (212, 399, 6, False, "Teléfono 1"),
        *_cuadricula(309, 398, "3000000000", paso=9.2),
        (283, 410, 7, True, "CLASIFICACIÓN"),
        (37, 445, 6, False, "46."), (47, 445, 6, False, "Código"),
        (83, 445, 6, False, "47."), (93, 445, 6, False, "Fecha inicio actividad"),
        (171, 445, 6, False, "48."), (181, 445, 6, False, "Código"),
        (217, 445, 6, False, "49."), (227, 445, 6, False, "Fecha inicio actividad"),
        (301, 447, 6, False, "50."), (311, 447, 6, False, "Código"),
        (452, 444, 6, False, "51."), (462, 444, 6, False, "Código"),
        *_cuadricula(33, 456, "4659", paso=10.6), *_cuadricula(79, 456, "20200315", paso=10),
        *_cuadricula(167, 456, "5611", paso=10.6), *_cuadricula(339, 456, "62016202", paso=10.5),
        (240, 470, 7, True, "Responsabilidades, Calidades y Atributos"),
        *[(71 + 20 * i, 483, 6, True, str(i + 1)) for i in range(10)],
        (30, 495, 6, False, "53."), (40, 495, 6, False, "Código"),
        *_cuadricula(65, 494, "".join(responsabilidades), paso=10),
    ]
    nombres = {"05": "Impuesto renta y compl. régimen ordinar", "07": "Retención en la fuente a título de rent",
               "13": "Gran contribuyente", "15": "Autorretenedor", "47": "Régimen Simple de Tributación - SIM",
               "48": "Impuesto sobre las ventas - IVA", "52": "Facturador electrónico"}
    for i, c in enumerate(responsabilidades):
        t.append((28, 506 + 11 * i, 7, False, f"{c}- {nombres.get(c, 'Otra')}"))
    t += [(28, 640, 6, False, "61."), (38, 640, 6, False, "Fecha"), (90, 640, 7, False, "2026-10-05 / 09:15:00AM")]
    return _pdf(t)


class LeerRutTest(TestCase):
    def test_persona_juridica(self):
        d = leer(rut_ficticio())
        self.assertEqual((d["nit"], d["dv"], d["razon_social"], d["tipo_contribuyente"]),
                         ("900123456", "8", "COMERCIALIZADORA DE PRUEBA SAS", "JURIDICA"))
        self.assertEqual((d["direccion"], d["correo"], d["telefono"]), ("CL 10 # 20-30 OF 401", "contacto@prueba.test", "3000000000"))
        self.assertEqual(d["departamento"], {"codigo": "05", "nombre": "Antioquia"})
        self.assertEqual(d["municipio"], {"codigo": "05001", "nombre": "Medellín"})
        self.assertEqual((d["ciiu_principal"], d["ciiu_principal_desde"], d["ciiu_secundaria"], d["otras_actividades"]),
                         ("4659", "2020-03-15", "5611", ["6201", "6202"]))
        self.assertEqual([r["codigo"] for r in d["responsabilidades"]], ["05", "07", "48", "52"])
        self.assertEqual(d["fecha_formulario"], "2026-10-05")
        self.assertTrue(d["agente_retencion"] and d["responsable_iva"] and d["facturador_electronico"])
        self.assertFalse(d["regimen_simple"] or d["gran_contribuyente"] or d["autorretenedor"])

    def test_regimen_simple_y_gran_contribuyente(self):
        d = leer(rut_ficticio(responsabilidades=("13", "15", "47")))
        self.assertTrue(d["gran_contribuyente"] and d["autorretenedor"] and d["regimen_simple"])
        self.assertFalse(d["agente_retencion"])

    def test_rechaza_lo_que_no_es_rut(self):
        with self.assertRaises(RutIlegible):
            leer(b"no es un pdf")
        with self.assertRaises(RutIlegible):
            leer(_pdf([(28, 40, 12, False, "Factura de venta")]))


class RutEnPlataformaTest(TestCase):
    def setUp(self):
        User.objects.create_superuser("root", "r@x.test", "Clave-larga-2026")
        self.op = P.cliente("root")
        self.org = Organizacion.objects.create(nombre="Firma", slug="firma", max_empresas=3)

    def test_leer_y_crear_empresa_con_responsabilidades(self):
        archivo = SimpleUploadedFile("rut.pdf", rut_ficticio(), content_type="application/pdf")
        r = self.op.post("/api/plataforma/rut/", {"archivo": archivo}, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        d = r.data
        self.assertEqual((d["nit"], d["dv"], d["dv_valido"], d["empresas_existentes"]), ("900123456", "8", True, []))
        cuerpo = {"organizacion": self.org.id, "programa_contable": "KAI", "predeterminados": False,
                  "responsabilidades": [x["codigo"] for x in d["responsabilidades"]], "datos_rut": d,
                  **{k: d[k] for k in ("nit", "dv", "razon_social", "agente_retencion", "agente_retencion_iva",
                                       "gran_contribuyente", "autorretenedor", "regimen_simple")}}
        r = self.op.post("/api/plataforma/empresas/", cuerpo, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        e = Empresa.objects.get(pk=r.data["id"])
        self.assertEqual(e.responsabilidades, "05,07,48,52")
        self.assertEqual(e.datos_rut["municipio"]["codigo"], "05001")
        self.assertNotIn("nit", e.datos_rut)  # solo se guardan los datos complementarios
        self.assertEqual(r.data["rut_fecha"], "2026-10-05")
        # Al leer otra vez el mismo RUT avisa que la empresa ya existe
        archivo = SimpleUploadedFile("rut.pdf", rut_ficticio(), content_type="application/pdf")
        r = self.op.post("/api/plataforma/rut/", {"archivo": archivo}, format="multipart")
        self.assertEqual([x["id"] for x in r.data["empresas_existentes"]], [e.id])

    def test_archivo_invalido(self):
        archivo = SimpleUploadedFile("rut.pdf", b"%PDF-1.4 basura", content_type="application/pdf")
        r = self.op.post("/api/plataforma/rut/", {"archivo": archivo}, format="multipart")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.op.post("/api/plataforma/rut/", {}, format="multipart").status_code, 400)

    def test_dv_que_no_cuadra(self):
        archivo = SimpleUploadedFile("rut.pdf", rut_ficticio(dv="3"), content_type="application/pdf")
        r = self.op.post("/api/plataforma/rut/", {"archivo": archivo}, format="multipart")
        self.assertFalse(r.data["dv_valido"])
