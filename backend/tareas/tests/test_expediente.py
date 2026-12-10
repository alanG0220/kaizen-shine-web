"""Expediente del cliente: manual operativo importado desde Word (sin contraseñas), seguimiento y carpetas de Drive."""
import io
import zipfile
from xml.sax.saxutils import escape

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from tareas.models import FichaCliente, Integrante

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _p(t):
    return f"<w:p><w:r><w:t>{escape(t)}</w:t></w:r></w:p>"


def _tbl(filas):
    return "<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc>{_p(c)}</w:tc>" for c in f) + "</w:tr>" for f in filas) + "</w:tbl>"


def manual_docx():
    cuerpo = "".join([
        _p("MANUAL OPERATIVO DEL CLIENTE FICTICIO S.A.S"), _p("Código: MP-099"), _p("Versión: 1.0"), _p("Elaboró: Auxiliar Uno"),
        _p("1\\. Información general del cliente"), _p("Nombre de la empresa:"), _p("Cliente Ficticio S.A.S"), _p("NIT"), _p("900555666"),
        _p("Persona de contacto"), _p("Laura Prueba"), _p("Celular"), _p("3000000000"),
        _p("2\\. Información contable"), _p("Software utilizado"), _p("☐ Siigo"), _p("☒ World Office"),
        _p("Periodicidad de entrega de información"), _p("☐ Semanal"), _p("☒ Mensual"),
        _p("3\\. RESPONSABLES"), _tbl([["CARGO", "NOMBRE", "FUNCION"], ["Auxiliar contable", "Auxiliar Uno", "Causar facturas"]]),
        _p("4\\. DOCUMENTOS QUE DEBE ENTREGAR EL CLIENTE"),
        _tbl([["DOCUMENTO", "FRECUENCIA", "RESPONSABLE", "MEDIO DE ENTREGA"], ["Facturas de compra", "Semanal", "Laura", "Drive"]]),
        _p("5\\. PROCEDIMIENTO GENERAL"), _p("Causación de facturas"),
        _tbl([["PASO", "ACTIVIDAD", "RESPONSABLE", "EVIDENCIA"], ["1", "Descargar de la DIAN", "Auxiliar", "XML"], ["2", "Causar", "Auxiliar", "Sistema"]]),
        _p("Conciliación bancaria"), _tbl([["PASO", "ACTIVIDAD", "RESPONSABLE", "EVIDENCIA"], ["1", "Descargar extractos", "Auxiliar", "PDF"]]),
        _p("PARTICULARIDADES DEL CLIENTE"), _p("Tiene dos puntos de venta"), _p("Las propinas se pagan quincenal"),
        _p("7\\. FECHAS IMPORTANTES"), _tbl([["ACTIVIDAD", "FECHA"], ["Cierre contable", "10 de cada mes"]]),
        _p("8\\. CLAVES Y ACCESOS"), _tbl([["PLATAFORMA", "USUARIO", "CONTRASEÑA", "RESPONDABLE"], ["Dian", "usuario-ficticio", "SECRETA-123", "Auxiliar"]]),
        _p("9\\. OBSERVACIONES IMPORTANTES"), _p("Verificar retenciones."),
        _p("10\\. CONTROL DE CAMBIOS"), _tbl([["VERSION", "FECHA", "DESCRIPCION", "RESPONSABLE"], ["1.0", "01/12/2026", "Creación", "Auxiliar"]]),
        _p("11\\. INDICADORES"), _tbl([["INDICADOR", "META"], ["Facturas causadas", "100%"]]),
        _p("Dir. Oficina ficticia"),
    ])
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{cuerpo}</w:body></w:document>')
    return b.getvalue()


class ExpedienteTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900555666", "Cliente Ficticio SAS")
        P.usuario("jefe", self.org, admin_org=True)
        self.c = P.cliente("jefe", self.e)
        self.ana = Integrante.objects.create(organizacion=self.org, nombre="Ana Ficticia")

    def test_importar_manual_sin_contrasenas(self):
        url = f"/api/tareas/clientes/{self.e.id}/manual/importar/"
        r = self.c.post(url, {"archivo": SimpleUploadedFile("MP-099.docx", manual_docx())}, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        m = r.data["manual"]
        self.assertEqual((m["cabecera"]["codigo"], m["general"]["empresa"], m["general"]["contacto"]), ("MP-099", "Cliente Ficticio S.A.S", "Laura Prueba"))
        self.assertEqual((m["software"], m["periodicidad"]), ("World Office", "Mensual"))
        self.assertEqual([p["nombre"] for p in m["procedimientos"]], ["Causación de facturas", "Conciliación bancaria"])
        self.assertEqual(len(m["procedimientos"][0]["pasos"]), 2)
        self.assertEqual(m["particularidades"], ["Tiene dos puntos de venta", "Las propinas se pagan quincenal"])
        self.assertEqual(m["observaciones"], ["Verificar retenciones."])
        self.assertEqual(m["accesos"][0]["usuario"], "usuario-ficticio")
        self.assertNotIn("SECRETA-123", str(m))
        self.assertTrue(any("contraseñas" in a for a in r.data["avisos"]))
        self.assertIsNone(FichaCliente.objects.filter(empresa=self.e).first() and FichaCliente.objects.get(empresa=self.e).manual_actualizado)
        self.c.post(url, {"archivo": SimpleUploadedFile("MP-099.docx", manual_docx()), "registrar": "1"}, format="multipart")
        d = self.c.get(f"/api/tareas/clientes/{self.e.id}/manual/").data
        self.assertEqual(d["manual"]["fechas"][0]["fecha"], "10 de cada mes")
        # Una contraseña escrita a mano tampoco se guarda
        man = d["manual"]
        man["accesos"].append({"plataforma": "Banco", "usuario": "x", "contraseña": "otra-secreta"})
        r = self.c.put(f"/api/tareas/clientes/{self.e.id}/manual/", {"manual": man}, format="json")
        self.assertNotIn("otra-secreta", str(r.data))

    def test_seguimiento_y_carpetas(self):
        url = f"/api/tareas/clientes/{self.e.id}/seguimiento/"
        r = self.c.post(url, {"tipo": "REU", "texto": "Reunión mensual", "compromiso": "Enviar extractos", "fecha_compromiso": "2026-01-10",
                              "responsable": self.ana.id}, format="json")
        self.assertEqual((r.status_code, r.data["vencido"], r.data["responsable"]["nombre"]), (201, True, "Ana Ficticia"))
        r = self.c.patch(f"/api/tareas/seguimiento/{r.data['id']}/", {"cumplido": True}, format="json")
        self.assertFalse(r.data["vencido"])
        r = self.c.post("/api/tareas/clientes/carpetas/", {"carpetas": [
            {"nombre": "CLIENTE FICTICIO SAS - 900555666", "url": "https://drive.google.com/drive/folders/abc"},
            {"nombre": "OTRO SAS - 900000999", "url": "https://drive.google.com/drive/folders/def"}]}, format="json")
        self.assertEqual((r.data["vinculadas"], r.data["sin_cliente"]), (["Cliente Ficticio SAS"], ["OTRO SAS - 900000999"]))
        self.assertEqual(self.c.get(f"/api/tareas/clientes/{self.e.id}/").data["carpeta_drive"], "https://drive.google.com/drive/folders/abc")

    def test_carpetas_desde_excel(self):
        import openpyxl

        wb = openpyxl.Workbook()
        wb.active.append(["CLIENTE FICTICIO SAS - 900555666", "https://drive.google.com/drive/folders/xyz"])
        b = io.BytesIO()
        wb.save(b)
        r = self.c.post("/api/tareas/clientes/carpetas/", {"archivo": SimpleUploadedFile("c.xlsx", b.getvalue())}, format="multipart")
        self.assertEqual(r.data["vinculadas"], ["Cliente Ficticio SAS"])


class BovedaTest(TestCase):
    def setUp(self):
        self.org = P.org("Firma Boveda")
        self.e = P.empresa(self.org, "900777111", "Boveda Ficticia SAS")
        P.usuario("admin-bov", self.org, admin_org=True)
        ger = P.usuario("gerente-bov", self.org)
        Integrante.objects.create(organizacion=self.org, nombre="Gerente", rol=Integrante.Rol.GERENTE, usuario=ger)
        self.admin = P.cliente("admin-bov", self.e)
        self.gerente = P.cliente("gerente-bov", self.e)

    def test_solo_el_administrador_y_solo_enlaces_de_bitwarden(self):
        url = f"/api/tareas/clientes/{self.e.id}/"
        self.assertEqual(self.admin.patch(url, {"boveda_url": "https://drive.google.com/x"}, format="json").status_code, 400)
        self.assertEqual(self.admin.patch(url, {"boveda_url": "mi-clave-123"}, format="json").status_code, 400)
        r = self.admin.patch(url, {"boveda_url": "https://vault.bitwarden.com/#/vault?folderId=abc"}, format="json")
        self.assertEqual((r.status_code, r.data["boveda_url"]), (200, "https://vault.bitwarden.com/#/vault?folderId=abc"))
        d = self.gerente.get(url).data
        self.assertEqual((d["ve_boveda"], "boveda_url" in d), (False, False))
        self.assertEqual(self.gerente.patch(url, {"boveda_url": ""}, format="json").status_code, 403)
