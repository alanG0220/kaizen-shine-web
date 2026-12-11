"""Clasificación ABC y toma física con datos ficticios: conteo ciego, diferencias, ajuste al kárdex y asiento."""
from decimal import Decimal as D
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from openpyxl import load_workbook

from config import pruebas as P
from contabilidad.models import Comprobante
from empresas.models import CuentaPUC
from inventario import toma_fisica as TF
from inventario.models import MovimientoInventario
from inventario.produccion import existencia, salida
from inventario.tests.test_produccion import ProduccionTest


class TomaFisicaTest(TestCase):
    def setUp(self):
        ProduccionTest.setUp(self)  # mismos productos ficticios, sin heredar sus pruebas
        self.emp.programa_contable = "KAI"
        self.emp.save(update_fields=["programa_contable"])
        CuentaPUC.objects.create(empresa=self.emp, codigo="519595", nombre="Otros")
        CuentaPUC.objects.create(empresa=self.emp, codigo="429551", nombre="Excedentes")
        # Ventas del periodo al costo: carne 8 kg (160.000), pasta 2 kg (24.000), tomate 1 kg (4.000)
        salida(self.carne, 8, "VEN")
        salida(self.pasta, 2, "VEN")
        salida(self.tomate, 1, "VEN")
        self.org = self.emp.organizacion
        P.usuario("conta", self.org, accesos=[(self.emp, "CON")])
        P.usuario("aux", self.org, accesos=[(self.emp, "AUX")])

    def test_abc(self):
        from django.utils import timezone

        hoy = timezone.localdate()
        a = TF.clasificacion_abc(self.emp, hoy, hoy)
        clase = {f["producto"]: f["clase"] for f in a["filas"]}
        self.assertEqual(clase["Carne molida"], "A")  # 85 % de las salidas: cruza el 80 % y sigue siendo A
        self.assertEqual(clase["Pasta lasaña"], "B")
        self.assertEqual(clase["Tomate para salsa"], "C")
        self.assertEqual(clase["Panela"], "C")  # sin salidas
        self.assertTrue(next(f for f in a["filas"] if f["producto"] == "Panela")["sin_movimiento"])
        self.assertEqual(a["total_salidas"], D("188000.00"))
        self.assertEqual({r["clase"]: r["frecuencia"] for r in a["resumen"]}["A"], "Cada mes")

    def test_toma_completa(self):
        aux, conta = P.cliente("aux", self.emp), P.cliente("conta", self.emp)
        self.assertEqual(aux.post("/api/inventario/tomas/", {}, format="json").status_code, 403)
        r = conta.post("/api/inventario/tomas/", {"clases": ["A", "B"]}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual({f["producto"] for f in r.data["filas"]}, {"Carne molida", "Pasta lasaña"})
        pk = r.data["id"]
        self.assertEqual(conta.post("/api/inventario/tomas/", {}, format="json").status_code, 400)  # ya hay una en conteo
        # conteo ciego: el auxiliar no ve el teórico
        r = aux.get(f"/api/inventario/tomas/{pk}/")
        self.assertTrue(r.data["ciego"])
        self.assertNotIn("teorico", r.data["filas"][0])
        # carne: teórico 2, cuenta 1,5 (faltan 0,5 kg a 20.000) · pasta: teórico 3, cuenta 3,25 (sobran 0,25 a 12.000)
        carne, pasta = self.carne.pk, self.pasta.pk
        aux.post(f"/api/inventario/tomas/{pk}/conteo/", {"conteos": [{"producto": carne, "contado": "1,5"}]}, format="json")
        r = conta.post(f"/api/inventario/tomas/{pk}/aplicar/", {}, format="json")
        self.assertIn("Faltan 1 productos", r.data["error"])
        # la pasta se cuenta con la plantilla de Excel
        wb = load_workbook(BytesIO(conta.get(f"/api/inventario/tomas/{pk}/plantilla/").content))
        ws = wb.active
        for fila in ws.iter_rows(min_row=2):
            if fila[1].value == "Pasta lasaña":
                fila[4].value = 3.25
        buf = BytesIO()
        wb.save(buf)
        r = aux.post(f"/api/inventario/tomas/{pk}/importar/", {"archivo": SimpleUploadedFile("t.xlsx", buf.getvalue())}, format="multipart")
        self.assertEqual(r.status_code, 200, r.data)
        r = conta.get(f"/api/inventario/tomas/{pk}/")
        self.assertEqual((r.data["faltante"], r.data["sobrante"], r.data["exactitud"]), (D("10000.00"), D("3000.00"), D("0.00")))
        self.assertEqual(aux.post(f"/api/inventario/tomas/{pk}/aplicar/", {}, format="json").status_code, 403)
        with self.captureOnCommitCallbacks(execute=True):
            r = conta.post(f"/api/inventario/tomas/{pk}/aplicar/", {}, format="json")
        self.assertEqual(r.data["estado"], "APL", r.data)
        self.assertEqual(existencia(self.carne), D("1.5"))
        self.assertEqual(existencia(self.pasta), D("3.25"))
        self.assertEqual(MovimientoInventario.objects.filter(origen="AJU", referencia=r.data["numero"]).count(), 2)
        c = Comprobante.objects.get(origen=f"inventario.toma:{pk}")
        movs = {m.cuenta.codigo: (m.debito, m.credito) for m in c.movimientos.select_related("cuenta")}
        self.assertEqual(movs["519595"], (D("10000.00"), D("0")))
        self.assertEqual(movs["429551"], (D("0"), D("3000.00")))
        self.assertEqual(movs["14050501"], (D("0"), D("7000.00")))  # neto: −10.000 + 3.000 en materias primas
        # aplicada: ya no se modifica
        r = aux.post(f"/api/inventario/tomas/{pk}/conteo/", {"conteos": [{"producto": carne, "contado": 9}]}, format="json")
        self.assertIn("aplicada", r.data["error"])

    def test_importar_rechaza_codigo_ajeno(self):
        t = TF.crear(self.emp)
        buf = BytesIO()
        from openpyxl import Workbook

        wb = Workbook()
        wb.active.append(TF.COLUMNAS)
        wb.active.append(["NOEXISTE", "x", "", "", 3, ""])
        wb.save(buf)
        buf.seek(0)
        with self.assertRaisesMessage(TF.ErrorToma, "No se cargó nada"):
            TF.importar(t, buf)
        TF.anular(t)
        self.assertEqual(TF.crear(self.emp).numero, "TF0002")
