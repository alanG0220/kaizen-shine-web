from datetime import date, datetime, timedelta

from django.test import TestCase
from django.utils import timezone

from config import pruebas as P
from tareas import servicios as S
from tareas.importar import importar_control
from tareas.models import Festivo, FichaCliente, Integrante, Obligacion, Responsabilidad, Tarea, Vencimiento


def hojas_de_prueba():
    """Un control pequeño con la misma forma del CONTROL_DE_TAREAS_KAIZEN (datos ficticios)."""
    return {
        "EQUIPO": [["Nombre", "Rol", "Correo", "Activo"], ["Ana Pérez", "Analista", "", "Sí"],
                   ["Rita Gómez", "Revisor", "", "Sí"], ["Gloria Ruiz", "Gerente", "", "Sí"]],
        "GUIA": [[None, None, None, "Obligaciones", "Estados", "Roles", "Aviso al cliente", "Régimen", "Responsabilidad", "Abreviatura"],
                 [None, None, None, "Retención en la fuente", "Pendiente", None, None, None, "Retención en la fuente", "RTE FTE"],
                 [None, None, None, "PILA (seguridad social)", None, None, None, None, "Seguridad social (PILA)", "PILA"],
                 [None, None, None, "Conciliaciones bancarias", None, None, None, None, "Contabilidad mensual", "CONCILIACIÓN"]],
        "CALENDARIO": [
            [],
            ["Clave", "Obligación", "Periodo", "Último dígito", "Fecha límite", "Fuente", "", "Festivos (Colombia)"],
            ["x", "Retención en la fuente", "Noviembre 2026", "1", "11/12/2026", "DIAN", "", "08/12/2026"],
            ["x", "Retención en la fuente", "Noviembre 2026", "4", "16/12/2026", "DIAN", "", "25/12/2026"],
            ["x", "PILA (seguridad social)", "Pago diciembre 2026", "3", "03/12/2026", "Decreto 1990 de 2016"],
            ["x", "Conciliaciones bancarias", "Noviembre 2026", "Todos", "03/12/2026", "Fecha interna Kaizen"],
        ],
        "CLIENTES": [
            ["Cliente", "NIT", "DV", "Último dígito", "Tipo", "Régimen", "IVA", "Agente de retención", "ReteICA Bogotá",
             "ICA Bogotá", "Anticipo SIMPLE", "Analista responsable", "Revisor", "Correo del cliente (avisos)",
             "Contacto del cliente", "Estado", "Observaciones", "Seguridad social (PILA)", "Nómina electrónica",
             "Contabilidad mensual", "Supersalud", "Telecomunicaciones (MinTIC y CRC)", "Programa contable",
             "Programa externo", "Liquidación de nómina", "Afiliaciones", "Cobro del servicio", "Factura (quién)",
             "Honorario mensual vigente"],
            ["ALFA SAS", "900111221", "1", "", "Persona jurídica", "Ordinario", "No", "Sí", "No", "No", "No",
             "Ana Pérez", "Rita Gómez", "", "", "Activo", "", "Sí", "No", "Sí", "No", "No", "World Office", "", "No",
             "No", "Mensual", "Kaizen BG", "$1.200.000"],
            ["BETA SAS", "900222334", "5", "", "Persona jurídica", "SIMPLE", "No", "Sí", "No", "No", "No",
             "Ana Pérez", "Rita Gómez", "", "", "Activo", "", "No", "No", "No", "No", "No", "SIIGO", "", "No",
             "No", "Anual", "", "-"],
        ],
        "TAREAS": [
            [],
            ["N°", "Cliente", "Entregado", "Obligación", "Periodo", "NIT", "Último dígito", "Analista",
             "Revisor asignado", "Fecha límite legal", "Fecha interna", "Días", "Alerta", "Estado",
             "Fecha de presentación", "N° de formulario", "Valor pagado", "Revisado por", "Fecha de revisión",
             "Soporte (enlace)", "Aviso al cliente", "Observaciones"],
            ["1", "ALFA SAS", "TRUE", "Retención en la fuente", "Noviembre 2026", "900111221", "1", "Ana Pérez",
             "Rita Gómez", "11/12/2026", "", "", "", "Presentada y pagada", "10/12/2026", "3501", "$450.000",
             "Rita Gómez", "09/12/2026", "", "Enviado", ""],
            # Sin último dígito ni fecha: el sistema la calcula con el NIT
            ["2", "BETA SAS", "FALSE", "Retención en la fuente", "Noviembre 2026", "900222334", "", "Ana Pérez",
             "Rita Gómez", "", "", "", "Sin fecha", "Pendiente", "", "", "", "", "", "", "Pendiente", ""],
            ["3", "ALFA SAS", "FALSE", "Conciliaciones bancarias", "Noviembre 2026", "900111221", "", "Ana Pérez",
             "Rita Gómez", "03/12/2026", "", "", "", "Pendiente", "", "", "", "", "", "", "", ""],
        ],
        # La lista de chequeo marca entregada la conciliación aunque TAREAS no lo diga
        "CONTABILIDAD MENSUAL": [
            ["Clave", "Cliente", "Obligación", "Periodo", "Fecha límite", "Días", "Alerta", "Analista", "Entregado"],
            ["ALFA SAS|Conciliaciones bancarias|Noviembre 2026", "ALFA SAS", "Conciliaciones bancarias",
             "Noviembre 2026", "", "", "", "Ana Pérez", "TRUE"],
        ],
    }


class FechasTest(TestCase):
    def test_digitos_y_dias_habiles(self):
        self.assertEqual((S.ultimo_digito("900.222.334"), S.ultimo_digito("")), ("4", ""))
        self.assertEqual(S.dia_habil_pila("830117818"), 4)  # 18 → día hábil 4 (BM3 paga el 4 de diciembre)
        self.assertEqual(S.dia_habil_pila("900562840"), 7)  # 40 → día hábil 7
        feriados = {date(2026, 12, 8)}
        self.assertEqual(S.restar_habiles(date(2026, 12, 11), 3, feriados), date(2026, 12, 7))  # salta el 8 festivo
        self.assertEqual(S.restar_habiles(date(2026, 12, 14), 3, set()), date(2026, 12, 9))  # salta el fin de semana
        self.assertEqual(S.dia_habil(2026, 12, 6, feriados), date(2026, 12, 9))

    def test_alertas(self):
        hoy = date(2026, 12, 2)
        t = Tarea(fecha_limite=None)
        self.assertEqual(S.alerta(t, hoy), (S.Alerta.SIN_FECHA, None))
        for dias, esperada in [(-1, S.Alerta.VENCIDA), (0, S.Alerta.HOY), (7, S.Alerta.SEMANA), (8, S.Alerta.A_TIEMPO)]:
            t.fecha_limite = hoy + timedelta(days=dias)
            self.assertEqual(S.alerta(t, hoy)[0], esperada)
        t.entregado = True
        self.assertEqual(S.alerta(t, hoy)[0], S.Alerta.CUMPLIDA)


class ImportarYReglasTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.r = importar_control(self.org, hojas_de_prueba())
        self.ana, self.rita, self.gloria = (Integrante.objects.get(nombre=n) for n in ("Ana Pérez", "Rita Gómez", "Gloria Ruiz"))
        for i, nombre in ((self.ana, "ana"), (self.rita, "rita"), (self.gloria, "gloria")):
            i.usuario = P.usuario(nombre, self.org)
            i.save()
        self.ret = Obligacion.objects.get(nombre="Retención en la fuente")

    def test_importacion(self):
        r = self.r
        self.assertEqual((r["integrantes"], r["obligaciones"], r["clientes_nuevos"], r["tareas_nuevas"]), (3, 3, 2, 3))
        self.assertEqual((r["festivos"], r["fechas_recuperadas"]), (2, 1))
        beta = Tarea.objects.get(empresa__nit="900222334")
        self.assertEqual((beta.fecha_limite, beta.fecha_interna), (date(2026, 12, 16), date(2026, 12, 11)))
        alfa = Tarea.objects.get(empresa__nit="900111221", obligacion=self.ret)
        self.assertEqual((alfa.estado, alfa.valor_pagado, alfa.revisado_por, alfa.numero_formulario),
                         ("PAG", 450000, self.rita, "3501"))
        self.assertEqual(alfa.fecha_interna, date(2026, 12, 7))  # 3 hábiles antes, sin el festivo del 8
        conc = Tarea.objects.get(obligacion__nombre="Conciliaciones bancarias")
        self.assertTrue(conc.entregado)  # venía marcada en la lista de chequeo
        self.assertEqual(conc.fecha_interna, date(2026, 12, 3))  # contabilidad: la fecha ya es interna
        ficha = FichaCliente.objects.get(empresa__nit="900111221")
        self.assertEqual(set(ficha.obligaciones.values_list("nombre", flat=True)),
                         {"Retención en la fuente", "PILA (seguridad social)", "Conciliaciones bancarias"})
        self.assertEqual((ficha.analista, ficha.honorario_mensual), (self.ana, 1200000))
        self.assertEqual(Obligacion.objects.get(nombre__startswith="PILA").calculo, "PIL")
        self.assertFalse(Obligacion.objects.get(nombre="Conciliaciones bancarias").requiere_revision)
        # Módulos según los servicios: ALFA lleva contabilidad mensual; BETA no tiene servicios con módulo
        self.assertEqual(sorted(ficha.empresa.modulos.values_list("modulo", flat=True)), ["CONT"])
        self.assertFalse(Tarea.objects.get(empresa__nit="900222334").empresa.modulos.exists())
        r2 = importar_control(self.org, hojas_de_prueba())  # se puede volver a correr
        self.assertEqual((r2["tareas_nuevas"], r2["tareas_actualizadas"], r2["clientes_nuevos"]), (0, 3, 0))

    def test_sin_revision_no_se_presenta(self):
        t = Tarea.objects.get(empresa__nit="900222334")
        user_ana = self.ana.usuario
        with self.assertRaisesMessage(S.ErrorTareas, "Sin revisión no se presenta"):
            S.cambiar_estado(t, "PAG", user_ana)
        t.refresh_from_db()
        with self.assertRaisesMessage(S.ErrorTareas, "Solo el revisor asignado"):
            S.revisar(t, user_ana)  # la analista no revisa
        otra = Tarea.objects.get(empresa__nit="900111221", obligacion=self.ret)
        otra.analista, otra.revisor = self.rita, self.gloria
        otra.save()
        with self.assertRaisesMessage(S.ErrorTareas, "no puede revisarla"):
            S.revisar(otra, self.rita.usuario)  # una revisora no revisa lo que ella misma preparó
        with self.assertRaisesMessage(S.ErrorTareas, "escriba las observaciones"):
            S.revisar(t, self.rita.usuario, aprobada=False)
        S.revisar(t, self.rita.usuario, aprobada=False, observacion="Falta el soporte de la base")
        self.assertEqual(Tarea.objects.get(pk=t.pk).estado, "DEV")
        S.revisar(t, self.gloria.usuario)  # la gerencia también revisa
        t.refresh_from_db()
        self.assertEqual((t.estado, t.revisado_por), ("REV", self.gloria))
        S.cambiar_estado(t, "PAG", user_ana)
        t.refresh_from_db()
        self.assertTrue(t.cumplida and t.cumplida_en and t.fecha_presentacion)
        self.assertEqual(t.comentarios.count(), 3)  # devolución, aprobación y presentación
        S.cambiar_estado(t, "PEN", user_ana)  # reabrir borra el cumplimiento
        self.assertIsNone(Tarea.objects.get(pk=t.pk).cumplida_en)

    def test_generar_periodo_y_metricas(self):
        Vencimiento.objects.create(obligacion=self.ret, periodo="Diciembre 2026", clave="1", fecha=date(2027, 1, 13))
        creadas, sin_fecha = S.generar_periodo(self.org, self.ret, "Diciembre 2026")
        self.assertEqual(len(creadas), 2)
        self.assertEqual(sin_fecha, ["BETA SAS"])  # falta su dígito 4 en el calendario de diciembre
        self.assertEqual(creadas[0].analista, self.ana)
        self.assertEqual(S.generar_periodo(self.org, self.ret, "Diciembre 2026")[0], [])  # no duplica
        pila = Obligacion.objects.get(nombre__startswith="PILA")
        Vencimiento.objects.create(obligacion=pila, periodo="Pago enero 2027", clave="5", fecha=date(2027, 1, 8))
        t, = S.generar_periodo(self.org, pila, "Pago enero 2027")[0]  # ALFA: 21 → día hábil 4
        self.assertIsNone(t.fecha_limite)
        Vencimiento.objects.create(obligacion=pila, periodo="Pago enero 2027", clave="4", fecha=date(2027, 1, 7))
        t.delete()
        t, = S.generar_periodo(self.org, pila, "Pago enero 2027")[0]
        self.assertEqual(t.fecha_limite, date(2027, 1, 7))
        # A tiempo: cumplida antes de la fecha límite
        beta = Tarea.objects.get(empresa__nit="900222334", periodo="Noviembre 2026")
        beta.entregado, beta.cumplida_en = True, timezone.make_aware(datetime(2026, 12, 20))
        beta.save()
        general, por_tablero, por_analista = S.metricas(Tarea.objects.filter(organizacion=self.org), date(2026, 12, 2))
        tablero = por_tablero[self.ret.responsabilidad_id]
        self.assertEqual((tablero["total"], tablero["cumplidas"], tablero["medibles"], tablero["a_tiempo"]), (4, 2, 2, 1))
        self.assertEqual(tablero["a_tiempo_pct"], 50)  # ALFA a tiempo (10/12 ≤ 11/12); BETA tarde (20/12 > 16/12)
        self.assertEqual(por_analista[self.ana.id]["total"], 6)


class ApiTareasTest(TestCase):
    def setUp(self):
        self.org = P.org()
        importar_control(self.org, hojas_de_prueba())
        self.ana = Integrante.objects.get(nombre="Ana Pérez")
        self.ana.usuario = P.usuario("ana", self.org)
        self.ana.save()
        self.c = P.cliente("ana")
        P.usuario("jefe", self.org, admin_org=True)
        self.jefe = P.cliente("jefe")

    def test_tablero_filtros_y_cambios(self):
        r = self.c.get("/api/tareas/resumen/").data
        self.assertEqual((r["general"]["total"], r["yo"]["nombre"], r["administra"]), (3, "Ana Pérez", False))
        self.assertEqual(len([t for t in r["tableros"] if t["total"]]), 2)
        mias = self.c.get("/api/tareas/?mias=1&abiertas=1").data
        self.assertEqual(len(mias), 1)
        t = mias[0]
        self.assertEqual((t["cliente"], t["fecha_limite"], t["alerta"]), ("BETA SAS", date(2026, 12, 16), t["alerta"]))
        r = self.c.patch(f"/api/tareas/{t['id']}/", {"estado": "PAG", "observaciones": "no debe quedar"}, format="json")
        self.assertIn("Sin revisión", r.data["error"])
        self.assertEqual(Tarea.objects.get(pk=t["id"]).observaciones, "")  # todo o nada
        r = self.c.patch(f"/api/tareas/{t['id']}/", {"estado": "PRE", "soporte": "https://drive.google.com/x",
                                                    "observaciones": "Base lista"}, format="json")
        self.assertEqual((r.data["estado_nombre"], r.data["soporte"]), ("En preparación", "https://drive.google.com/x"))
        r = self.c.patch(f"/api/tareas/{t['id']}/", {"entregado": True}, format="json")
        self.assertEqual(r.data["alerta"], "Cumplida")
        self.c.post(f"/api/tareas/{t['id']}/comentarios/", {"texto": "Cliente envió extractos"}, format="json")
        historial = self.c.get(f"/api/tareas/{t['id']}/comentarios/").data
        self.assertEqual(historial[0]["texto"], "Cliente envió extractos")
        self.assertEqual(len(self.c.get("/api/tareas/?buscar=beta").data), 1)
        self.assertEqual(len(self.c.get("/api/tareas/?alerta=Cumplida").data), 3)

    def test_permisos(self):
        self.assertEqual(self.c.post("/api/tareas/generar/", {}, format="json").status_code, 403)
        o = Obligacion.objects.get(nombre="Retención en la fuente")
        r = self.jefe.post("/api/tareas/generar/", {"obligacion": o.id, "periodo": "Diciembre 2026"}, format="json")
        self.assertEqual(r.data["creadas"], 2)
        empresa = Tarea.objects.first().empresa
        P.usuario("cli", cliente_de=empresa)
        self.assertEqual(P.cliente("cli", empresa).get("/api/tareas/").status_code, 403)
        otra = P.org("Otra firma", "900999999")
        P.usuario("ajeno", otra)
        ajeno = P.cliente("ajeno")
        self.assertEqual(ajeno.get("/api/tareas/").data, [])
        tarea = Tarea.objects.first()
        self.assertEqual(ajeno.patch(f"/api/tareas/{tarea.id}/", {"estado": "PRE"}, format="json").status_code, 404)
        self.assertEqual(self.c.post("/api/tareas/importar/", {}).status_code, 403)


class FichasClientesTest(TestCase):
    def setUp(self):
        self.org = P.org()
        importar_control(self.org, hojas_de_prueba())
        self.ana = Integrante.objects.get(nombre="Ana Pérez")
        self.ana.usuario = P.usuario("ana", self.org)
        self.ana.save()
        self.analista = P.cliente("ana")
        P.usuario("jefe", self.org, admin_org=True)
        self.jefe = P.cliente("jefe")
        self.beta = FichaCliente.objects.get(empresa__nit="900222334").empresa
        self.nuevo = Integrante.objects.create(organizacion=self.org, nombre="Luis Mora", rol="ANA")

    def test_lista_y_honorarios_solo_para_gerencia(self):
        r = self.analista.get("/api/tareas/clientes/").data
        self.assertFalse(r["administra"])
        beta = next(c for c in r["clientes"] if c["nit"] == "900222334")
        self.assertEqual((beta["analista"]["nombre"], beta["abiertas"]), ("Ana Pérez", 1))
        self.assertNotIn("honorario_mensual", beta)
        alfa = next(c for c in self.jefe.get("/api/tareas/clientes/").data["clientes"] if c["nit"] == "900111221")
        self.assertEqual(alfa["honorario_mensual"], 1200000)

    def test_analista_corrige_contacto_pero_no_asignaciones(self):
        url = f"/api/tareas/clientes/{self.beta.id}/"
        r = self.analista.patch(url, {"correo_avisos": "conta@beta.test", "contacto": "Marta"}, format="json")
        self.assertEqual((r.status_code, r.data["correo_avisos"]), (200, "conta@beta.test"))
        self.assertEqual(len(r.data["tareas_abiertas"]), 1)
        self.assertEqual(self.analista.patch(url, {"analista": self.nuevo.id}, format="json").status_code, 403)
        self.assertEqual(self.analista.patch(url, {"honorario_mensual": "1"}, format="json").status_code, 403)
        self.assertEqual(self.analista.patch(url, {"correo_avisos": "no-es-correo"}, format="json").status_code, 400)

    def test_reasignar_y_obligaciones(self):
        url = f"/api/tareas/clientes/{self.beta.id}/"
        self.jefe.patch(url, {"analista": self.nuevo.id}, format="json")
        self.assertEqual(Tarea.objects.get(empresa=self.beta).analista, self.ana)  # sin reasignar: la tarea sigue igual
        r = self.jefe.patch(url, {"analista": self.nuevo.id, "reasignar_abiertas": True}, format="json")
        self.assertEqual(r.data["tareas_abiertas"][0]["analista"]["nombre"], "Luis Mora")
        pila = Obligacion.objects.get(nombre="PILA (seguridad social)")
        r = self.jefe.patch(url, {"obligaciones": [pila.id]}, format="json")
        self.assertEqual(r.data["obligaciones"], [pila.id])
        creadas, _ = S.generar_periodo(self.org, pila, "Pago enero 2027")
        self.assertEqual([t.empresa for t in creadas if t.empresa == self.beta], [self.beta])

    def test_aislamiento_entre_firmas(self):
        otra = P.org("Otra firma", "900999999")
        ajena = Integrante.objects.create(organizacion=otra, nombre="Ajena")
        obligacion_ajena = Obligacion.objects.create(
            responsabilidad=Responsabilidad.objects.create(organizacion=otra, nombre="X"), nombre="Y")
        url = f"/api/tareas/clientes/{self.beta.id}/"
        r = self.jefe.patch(url, {"revisor": ajena.id, "obligaciones": [obligacion_ajena.id]}, format="json")
        self.assertEqual(set(r.data), {"revisor", "obligaciones"})
        P.usuario("ajeno", otra)
        self.assertEqual(P.cliente("ajeno").get(url).status_code, 404)


class CalendarioTest(TestCase):
    def test_festivos_colombia(self):
        from tareas.calendario import festivos_colombia
        f = {d for d, _ in festivos_colombia(2027)}
        esperados = {date(2027, 1, 1), date(2027, 1, 11), date(2027, 3, 22), date(2027, 3, 25), date(2027, 3, 26),
                     date(2027, 5, 1), date(2027, 5, 10), date(2027, 5, 31), date(2027, 6, 7), date(2027, 7, 5),
                     date(2027, 7, 20), date(2027, 8, 7), date(2027, 8, 16), date(2027, 10, 18), date(2027, 11, 1),
                     date(2027, 11, 15), date(2027, 12, 8), date(2027, 12, 25)}
        self.assertEqual(f, esperados)

    def test_reglas_reproducen_el_calendario_2026(self):
        from tareas.calendario import Habiles, festivos_colombia, reglas
        h = Habiles({d for a in (2026, 2027) for d, _ in festivos_colombia(a)})
        r = {(o, p, k): f for o, p, k, f, _ in reglas(2026, h)}
        # Fechas del calendario DIAN 2026 y del control de Kaizen
        self.assertEqual(r[("Retención en la fuente", "Noviembre 2026", "1")], date(2026, 12, 10))
        self.assertEqual(r[("Retención en la fuente", "Diciembre 2026", "0")], date(2027, 1, 26))
        self.assertEqual(r[("IVA bimestral", "Bimestre 6 2026 (nov-dic)", "1")], date(2027, 1, 13))
        self.assertEqual(r[("IVA cuatrimestral", "Cuatrimestre 3 2026 (sep-dic)", "5")], date(2027, 1, 19))
        self.assertEqual(r[("PILA (seguridad social)", "Pago diciembre 2026", "4")], date(2026, 12, 4))
        self.assertEqual(r[("Nómina electrónica", "Nómina noviembre 2026", "Todos")], date(2026, 12, 15))
        self.assertEqual(r[("Liquidación de nómina", "Diciembre 2026", "Todos")], date(2026, 12, 31))
        self.assertEqual(r[("Contraprestación MinTIC", "Trimestre 4 2026 (oct-dic)", "Todos")], date(2027, 1, 29))

    def test_cargar_sin_sobrescribir(self):
        from tareas import calendario
        org = P.org()
        importar_control(org, hojas_de_prueba())
        ret = Obligacion.objects.get(nombre="Retención en la fuente")
        Vencimiento.objects.create(obligacion=ret, periodo="Enero 2027", clave="1", fecha=date(2027, 2, 12), fuente="manual")
        r = calendario.cargar(org, 2027)
        self.assertEqual(r["festivos"], 36)  # 2027 y 2028
        self.assertEqual(len(r["diferentes"]), 1)  # la manual se respeta y se reporta
        self.assertEqual(Vencimiento.objects.get(obligacion=ret, periodo="Enero 2027", clave="1").fecha, date(2027, 2, 12))
        self.assertIn("IVA bimestral", r["sin_obligacion"])  # el control de prueba no la tiene
        conc = Obligacion.objects.get(nombre="Conciliaciones bancarias")
        self.assertEqual(Vencimiento.objects.get(obligacion=conc, periodo="Marzo 2027").fecha, date(2027, 4, 12))  # día hábil 8 de abril
        self.assertEqual(calendario.cargar(org, 2027)["vencimientos"], 0)  # se puede repetir
        # Con el calendario cargado, el periodo nuevo sale con fecha
        creadas, sin_fecha = S.generar_periodo(org, ret, "Febrero 2027")
        self.assertEqual((len(creadas), sin_fecha), (2, []))


class AvisosTest(TestCase):
    def setUp(self):
        from unittest import mock
        self.org = P.org()
        importar_control(self.org, hojas_de_prueba())
        FichaCliente.objects.filter(empresa__nit="900222334").update(correo_avisos="contabilidad@beta.test")
        Integrante.objects.filter(nombre="Ana Pérez").update(correo="ana@kaizen.test")
        self.hoy = date(2026, 12, 10)  # BETA vence el 16/12; ALFA ya está pagada
        self.envio = mock.patch("tareas.avisos.enviar_correo", return_value=True)
        self.enviar_correo = self.envio.start()
        self.addCleanup(self.envio.stop)

    def test_vista_previa_y_envio(self):
        from tareas import avisos
        previa = avisos.vista_previa(self.org, 7, self.hoy)
        self.assertEqual([(p["cliente"], p["correo"], len(p["tareas"])) for p in previa],
                         [("BETA SAS", "contabilidad@beta.test", 1)])
        self.assertEqual(avisos.vista_previa(self.org, 3, self.hoy), [])  # el 16/12 está a 6 días
        r = avisos.enviar(self.org, None, 7, self.hoy)
        self.assertEqual((r["enviados"], r["tareas_avisadas"], r["sin_correo"]), (1, 1, []))
        para, asunto, html, texto = self.enviar_correo.call_args.args
        self.assertEqual(para, "contabilidad@beta.test")
        self.assertIn("miércoles 16 de diciembre", html)
        self.assertIn("viernes 11 de diciembre", html)  # pide la información para la fecha interna
        self.assertEqual(self.enviar_correo.call_args.kwargs["responder_a"], "ana@kaizen.test")
        t = Tarea.objects.get(empresa__nit="900222334")
        self.assertEqual(t.aviso_cliente, "ENV")
        self.assertIn("contabilidad@beta.test", t.comentarios.first().texto)
        self.assertEqual(avisos.enviar(self.org, None, 7, self.hoy)["enviados"], 0)  # no se repite

    def test_sin_correo_y_falla(self):
        from tareas import avisos
        FichaCliente.objects.filter(empresa__nit="900222334").update(correo_avisos="")
        self.assertEqual(avisos.enviar(self.org, None, 7, self.hoy)["sin_correo"], ["BETA SAS"])
        FichaCliente.objects.filter(empresa__nit="900222334").update(correo_avisos="x@beta.test")
        self.enviar_correo.return_value = False
        self.assertEqual(avisos.enviar(self.org, None, 7, self.hoy)["fallidos"], ["BETA SAS"])
        self.assertEqual(Tarea.objects.get(empresa__nit="900222334").aviso_cliente, "PEN")  # se reintenta después

    def test_api_solo_gerencia(self):
        ana = Integrante.objects.get(nombre="Ana Pérez")
        ana.usuario = P.usuario("ana", self.org)
        ana.save()
        self.assertEqual(P.cliente("ana").get("/api/tareas/avisos/").status_code, 403)
        P.usuario("jefe", self.org, admin_org=True)
        jefe = P.cliente("jefe")
        self.assertEqual(jefe.get("/api/tareas/avisos/?dias=500").status_code, 200)
        self.assertEqual(jefe.get("/api/tareas/avisos/?dias=x").status_code, 400)
