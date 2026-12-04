"""Activos fijos: depreciación en línea recta, venta y retiro, anulación, carga inicial y cuadre (datos ficticios)."""
import io
from datetime import date
from decimal import Decimal

import openpyxl
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from config import pruebas as P
from contabilidad import activos as AF
from contabilidad import servicios as S
from contabilidad.models import ActivoFijo, Clase, Comprobante, DepreciacionActivo
from empresas import puc
from empresas.models import CuentaPUC

D = Decimal


class ActivosTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.e = P.empresa(self.org, "900555666", programa="KAI")
        puc.aplicar(self.e)
        P.usuario("con", self.org, accesos=[(self.e, "CON")])
        P.usuario("aux", self.org, accesos=[(self.e, "AUX")])
        self.c = P.cliente("con", self.e)
        self.cuenta = lambda codigo: CuentaPUC.objects.get(empresa=self.e, codigo=codigo)
        # Compra del horno (entra por causación o comprobante, no por el módulo de activos)
        S.contabilizar(self.e, date(2027, 1, 10), Clase.MANUAL,
                       [S.Linea(cuenta=self.cuenta("153605"), debito=D("12000000")),
                        S.Linea(cuenta=self.cuenta("111005"), credito=D("12000000"))], "Compra horno")

    def crear(self, **kw):
        datos = {"codigo": "AF-1", "nombre": "Horno ficticio", "grupo": "RES", "fecha_compra": "2027-01-10",
                 "costo": "12000000"} | kw
        return self.c.post("/api/contabilidad/activos/", datos, format="json")

    def test_cuentas_y_vida_util_sugeridas(self):
        r = self.crear()
        self.assertEqual(r.status_code, 201, r.data)
        a = ActivoFijo.objects.get(pk=r.data["id"])
        self.assertEqual((a.cuenta_activo.codigo, a.cuenta_depreciacion.codigo, a.cuenta_gasto.codigo, a.vida_util_meses),
                         ("153605", "159230", "516030", 120))
        r = self.crear(codigo="AF-2", nombre="Portátil", grupo="COM", area="VEN", costo="3600000")
        self.assertEqual((r.data["cuentas"]["gasto"][:6], r.data["vida_util_meses"]), ("526020", 60))
        # Validaciones
        self.assertIn("costo", self.crear(codigo="X", costo="0").data)
        self.assertIn("codigo", self.crear().data)  # repetido
        self.assertIn("vida_util_meses", self.crear(codigo="T", grupo="TER", vida_util_meses=12).data)
        aux = P.cliente("aux", self.e)
        self.assertEqual(aux.post("/api/contabilidad/activos/", {}, format="json").status_code, 403)
        self.assertEqual(aux.get("/api/contabilidad/activos/").status_code, 200)

    def test_depreciacion_mes_a_mes_y_anulacion(self):
        self.crear(vida_util_meses=36, valor_residual="1200000")  # (12.000.000 − 1.200.000) / 36 = 300.000
        r = self.c.post("/api/contabilidad/activos/depreciar/", {"anio": 2027, "mes": 1}, format="json").data
        self.assertEqual((r["total"], r["registrado"]), (D("300000.00"), False))
        r = self.c.post("/api/contabilidad/activos/depreciar/", {"anio": 2027, "mes": 1, "registrar": True}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        comp = Comprobante.objects.get(pk=r.data["comprobante"]["id"])
        movs = {m.cuenta.codigo: (m.debito, m.credito) for m in comp.movimientos.select_related("cuenta")}
        self.assertEqual(movs, {"516030": (D("300000"), 0), "159230": (0, D("300000"))})
        self.assertIn("ya está contabilizada",
                      self.c.post("/api/contabilidad/activos/depreciar/", {"anio": 2027, "mes": 1, "registrar": 1},
                                  format="json").data["error"])
        # Anular devuelve el mes para volver a correrlo
        S.anular(comp, "Prueba")
        self.assertFalse(DepreciacionActivo.objects.exists())
        r = self.c.post("/api/contabilidad/activos/depreciar/", {"anio": 2027, "mes": 1, "registrar": 1}, format="json")
        self.assertEqual(r.status_code, 201)
        # Ya depreciado febrero, enero no se puede volver a correr fuera de orden
        self.c.post("/api/contabilidad/activos/depreciar/", {"anio": 2027, "mes": 2, "registrar": 1}, format="json")
        a = ActivoFijo.objects.get()
        e = AF.estado_de(a)
        self.assertEqual((e["depreciado"], e["meses_restantes"]), (D("600000"), 34))
        self.assertIn("ya está contabilizada", self.c.post("/api/contabilidad/activos/depreciar/",
                                                           {"anio": 2027, "mes": 1, "registrar": 1}, format="json").data["error"])

    def test_ultimo_mes_cierra_en_el_residual_y_activo_que_llega_depreciado(self):
        # Llega de World Office con 10 de 12 meses depreciados (1.000.000 de 1.200.000)
        self.crear(codigo="AF-9", grupo="COM", costo="1300000", valor_residual="100000", vida_util_meses=12,
                   depreciacion_inicial="1000000", meses_depreciados_inicial=10, fecha_compra="2026-03-01")
        valores = []
        for mes in (1, 2, 3):
            r = self.c.post("/api/contabilidad/activos/depreciar/", {"anio": 2027, "mes": mes, "registrar": 1}, format="json")
            valores.append(r.data["total"])
        self.assertEqual(valores, [D("100000.00"), D("100000.00"), D("0")])
        a = ActivoFijo.objects.get(codigo="AF-9")
        self.assertEqual(AF.estado_de(a)["valor_en_libros"], D("100000"))

    def test_venta_con_utilidad_y_retiro(self):
        self.crear(vida_util_meses=120)
        self.c.post("/api/contabilidad/activos/depreciar/", {"anio": 2027, "mes": 1, "registrar": 1}, format="json")
        a = ActivoFijo.objects.get()
        caja = self.cuenta("110505")
        r = self.c.post(f"/api/contabilidad/activos/{a.id}/baja/",
                        {"fecha": "2027-02-15", "motivo": "VEN", "precio": "12500000", "contrapartida": caja.id},
                        format="json")
        self.assertEqual(r.status_code, 201, r.data)
        comp = Comprobante.objects.get(origen=f"activos.baja:{a.id}")
        movs = {m.cuenta.codigo: (m.debito, m.credito) for m in comp.movimientos.select_related("cuenta")}
        # Libros 11.900.000; precio 12.500.000 → utilidad 600.000
        self.assertEqual(movs, {"159230": (D("100000"), 0), "153605": (0, D("12000000")), "110505": (D("12500000"), 0),
                                "424536": (0, D("600000"))})
        self.assertEqual(r.data["estado"], "VEN")
        # Ya vendido: no se deprecia ni se vende otra vez
        self.assertEqual(self.c.post("/api/contabilidad/activos/depreciar/", {"anio": 2027, "mes": 2}, format="json").data["total"], 0)
        self.assertIn("ya fue vendido", self.c.post(f"/api/contabilidad/activos/{a.id}/baja/",
                                                    {"fecha": "2027-02-16", "motivo": "RET"}, format="json").data["error"])
        # Anular la venta devuelve el activo a uso; el retiro lleva el valor en libros a 531030
        S.anular(comp, "Se reversó la venta")
        a.refresh_from_db()
        self.assertEqual(a.estado, "ACT")
        self.c.post(f"/api/contabilidad/activos/{a.id}/baja/", {"fecha": "2027-02-20", "motivo": "RET"}, format="json")
        comp = Comprobante.objects.filter(origen=f"activos.baja:{a.id}", estado="CON").get()
        movs = {m.cuenta.codigo: (m.debito, m.credito) for m in comp.movimientos.select_related("cuenta")}
        self.assertEqual(movs["531030"], (D("11900000"), 0))

    def test_no_se_editan_cifras_despues_de_depreciar(self):
        r = self.crear(vida_util_meses=120)
        self.c.post("/api/contabilidad/activos/depreciar/", {"anio": 2027, "mes": 1, "registrar": 1}, format="json")
        r2 = self.c.patch(f"/api/contabilidad/activos/{r.data['id']}/", {"costo": "13000000"}, format="json")
        self.assertEqual(r2.status_code, 400)
        r2 = self.c.patch(f"/api/contabilidad/activos/{r.data['id']}/", {"ubicacion": "Cocina caliente"}, format="json")
        self.assertEqual((r2.status_code, r2.data["ubicacion"]), (200, "Cocina caliente"))

    def test_carga_desde_excel_y_cuadre(self):
        wb = openpyxl.Workbook()
        wb.active.append(["INVENTARIO DE ACTIVOS FICTICIO"])
        wb.active.append(["Código", "Nombre", "Grupo", "Cuenta", "Fecha compra", "Costo", "Vida útil meses",
                          "Depreciación acumulada", "Meses depreciados"])
        wb.active.append(["H-1", "Horno", "Equipo de hoteles y restaurantes", "", date(2027, 1, 10), "12.000.000", 120, 0, 0])
        wb.active.append(["H-2", "Mesa ficticia", "Muebles", "", "15/01/2027", 500000, "", 0, 0])
        wb.active.append(["H-3", "Sin grupo", "Nave espacial", "", "2027-01-01", 1, "", 0, 0])
        b = io.BytesIO()
        wb.save(b)
        archivo = lambda: SimpleUploadedFile("activos.xlsx", b.getvalue())  # noqa: E731
        r = self.c.post("/api/contabilidad/activos/importar/", {"archivo": archivo(), "registrar": "1"}, format="multipart").data
        self.assertEqual((r["creados"], len(r["errores"])), ([], 1))  # con errores no guarda nada
        self.assertIn("Nave espacial", r["errores"][0])
        self.assertFalse(ActivoFijo.objects.exists())
        wb.active.delete_rows(5)
        b = io.BytesIO()
        wb.save(b)
        r = self.c.post("/api/contabilidad/activos/importar/", {"archivo": archivo(), "registrar": "1"}, format="multipart").data
        self.assertEqual((len(r["creados"]), r["total_costo"]), (2, D("12500000")))
        mesa = ActivoFijo.objects.get(codigo="H-2")
        self.assertEqual((mesa.grupo, mesa.vida_util_meses, mesa.cuenta_activo.codigo[:4]), ("OFI", 120, "1524"))
        # Cuadre: el horno está en el libro; la mesa no se ha contabilizado
        c = self.c.get("/api/contabilidad/activos/cuadre/", {"corte": "2027-01-31"}).data
        filas = {f["cuenta"][:4]: f for f in c["filas"]}
        self.assertEqual((c["cuadra"], filas["1536"]["diferencia"], filas["1524"]["diferencia"]), (False, 0, D("-500000")))
        self.assertEqual(self.c.get("/api/contabilidad/activos/importar/").status_code, 200)  # plantilla
