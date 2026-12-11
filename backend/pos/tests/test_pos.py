"""POS: el caso real de Siigo (Gyoza de camarón), propina, domicilio, selecciones, impresoras, cierre y turno."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from config import pruebas as P
from empresas.models import CuentaPUC, FormaPago, Impuesto, Sede
from inventario.models import GrupoInventario, IngredienteReceta, ProductoEmpresa, ProductoMaestro, Receta, UnidadMedida
from pos.models import (
    CategoriaCarta, Impresora, ItemCarta, ListaPrecios, Modo, OpcionSeleccion, GrupoSeleccion, PrecioLista, PuntoVenta, RutaImpresion,
    SeleccionItem, Turno, Venta,
)
from pos.servicios import (
    ErrorPOS, abrir_turno, agregar, calcular, cerrar, cerrar_turno, cola_impresion, enviar_comandas, movimiento_caja,
    nueva_venta, turnos_vencidos,
)

D = Decimal
u = lambda c: UnidadMedida.objects.get(codigo=c)


@override_settings(POS_ENVIADOR="pos.dian.EnviadorFalso")
class POSTest(TestCase):
    def setUp(self):
        self.org = P.org()
        self.emp = P.empresa(self.org, "901000111", "Cacao Básico", modulos=["POS", "COST"])
        self.cajero = User.objects.create_user("cajero")
        sede = Sede.objects.create(empresa=self.emp, nombre="Principal", centro_costo="01", municipio="11001")
        c = lambda codigo, nombre: CuentaPUC.objects.create(empresa=self.emp, codigo=codigo, nombre=nombre)
        self.caja, self.banco = c("11050501", "Caja general"), c("11100501", "Bancos")
        Impuesto.objects.create(empresa=self.emp, tipo="INC", nombre="Impoconsumo 8%", porcentaje=8,
                                cuenta_ventas=c("24950501", "Impuesto al consumo por pagar"))
        self.fp_efectivo = FormaPago.objects.create(empresa=self.emp, nombre="Efectivo", es_credito=False, cuenta=self.caja)
        self.fp_tarjeta = FormaPago.objects.create(empresa=self.emp, nombre="Datáfono", es_credito=False, cuenta=self.banco)
        from facturacion_electronica.models import ConfiguracionEmisor, ResolucionNumeracion
        self.emisor = ConfiguracionEmisor.objects.create(empresa=self.emp)
        hoy = timezone.localdate()
        res = lambda tipo, prefijo: ResolucionNumeracion.objects.create(
            emisor=self.emisor, tipo_documento=tipo, numero_resolucion="18764000000001", fecha_resolucion=hoy,
            prefijo=prefijo, desde=1, hasta=5000, vigencia_desde=hoy - timedelta(days=10), vigencia_hasta=hoy + timedelta(days=700))
        self.res_pos, self.res_fe = res("20", "POS"), res("01", "FE")
        self.punto = PuntoVenta.objects.create(
            empresa=self.emp, sede=sede, nombre="Caja 1", resolucion=self.res_pos, cuenta_ingresos=c("41400501", "Restaurante"),
            cuenta_propinas=c("28150501", "Propinas para terceros"), recargo_domicilio_modo=Modo.VALOR,
            recargo_domicilio=D("3000"), cuenta_recargo_domicilio=c("28150502", "Domicilios para terceros"),
            cuenta_inventario=c("14050501", "Materias primas"), cuenta_costo=c("61400501", "Costo restaurante"))
        # Carta e impresoras
        self.salida = Impresora.objects.create(punto_venta=self.punto, nombre="Caja", uso=Impresora.Uso.SALIDA)
        self.caliente = Impresora.objects.create(punto_venta=self.punto, nombre="Cocina caliente", direccion="192.168.1.50:9100")
        self.bar = Impresora.objects.create(punto_venta=self.punto, nombre="Bar")
        self.entradas = CategoriaCarta.objects.create(empresa=self.emp, nombre="Entradas")
        self.bebidas = CategoriaCarta.objects.create(empresa=self.emp, nombre="Bebidas")
        RutaImpresion.objects.create(punto_venta=self.punto, categoria=self.entradas, impresora=self.caliente)
        RutaImpresion.objects.create(punto_venta=self.punto, categoria=self.bebidas, impresora=self.bar)
        # Receta con costo y selecciones de empaque
        pes, emp = GrupoInventario.objects.get(prefijo="PES"), GrupoInventario.objects.get(prefijo="EMP")
        self.camaron = ProductoEmpresa.objects.create(
            empresa=self.emp, costo_promedio=D("60000"),
            producto=ProductoMaestro.objects.create(nombre="Camarón tigre", grupo=pes, unidad=u("KGM")))
        self.caja_sushi = ProductoEmpresa.objects.create(
            empresa=self.emp, costo_promedio=D("900"),
            producto=ProductoMaestro.objects.create(nombre="Caja de sushi", grupo=emp, unidad=u("94")))
        gyoza = Receta.objects.create(empresa=self.emp, nombre="Gyoza de camarón")
        IngredienteReceta.objects.create(receta=gyoza, producto=self.camaron, unidad=u("GRM"), cantidad_bruta=D("80"))
        self.gyoza = ItemCarta.objects.create(empresa=self.emp, categoria=self.entradas, receta=gyoza,
                                              nombre="GYOZA DE CAMARON", codigo="CM056", precio=D("15990"))
        self.g_caja = GrupoSeleccion.objects.create(empresa=self.emp, nombre="Caja de sushi 1 rollo", obligatorio=True, minimo=1)
        self.o_caja = OpcionSeleccion.objects.create(grupo=self.g_caja, nombre="Caja", producto=self.caja_sushi,
                                                     cantidad=1, unidad=u("94"))
        self.g_salsa = GrupoSeleccion.objects.create(empresa=self.emp, nombre="Salsa adicional", maximo=2)
        self.o_salsa = OpcionSeleccion.objects.create(grupo=self.g_salsa, nombre="Salsa de maracuyá", ajuste_precio=D("2160"))
        SeleccionItem.objects.create(item=self.gyoza, grupo=self.g_caja)
        SeleccionItem.objects.create(item=self.gyoza, grupo=self.g_salsa)
        self.gaseosa = ItemCarta.objects.create(
            empresa=self.emp, categoria=self.bebidas, nombre="Gaseosa", precio=D("5400"),
            producto=ProductoEmpresa.objects.create(empresa=self.emp, costo_promedio=D("2000"),
                                                    producto=ProductoMaestro.objects.get(nombre="Gaseosa")))
        self.turno = abrir_turno(self.punto, self.cajero, D("100000"))

    def test_caso_real_siigo_gyoza_con_propina(self):
        v = nueva_venta(self.punto, self.cajero, mesa="Mesa 1")
        agregar(v, self.gyoza, 1, [self.o_caja.id])
        t = calcular(v)
        self.assertEqual((t.base, t.inc, t.propina, t.total),
                         (D("14805.56"), D("1184.44"), D("1481"), D("17471")))  # SIIGO: 17.470,56; Kaizen redondea la propina al peso

    def test_impuesto_y_precio_segun_canal(self):
        """Grupo 3 del SIMPLE o régimen ordinario: la botella lleva impoconsumo en la mesa e IVA para llevar, con
        otro precio para llevar."""
        vino = ItemCarta.objects.create(
            empresa=self.emp, categoria=self.bebidas, nombre="Vino tinto ficticio", precio=D("108000"),
            tarifa_inc=D("8"), tarifa_iva=D("19"), impuesto_mesa="INC", impuesto_llevar="IVA", impuesto_domicilio="IVA",
            producto=self.gaseosa.producto)
        vino.full_clean()
        llevar = ListaPrecios.objects.create(empresa=self.emp, nombre="Para llevar")
        PrecioLista.objects.create(lista=llevar, item=vino, precio=D("119000"))
        self.punto.lista_llevar = llevar
        self.punto.save()
        mesa = nueva_venta(self.punto, self.cajero, mesa="Mesa 2")
        agregar(mesa, vino)
        t = calcular(mesa)
        self.assertEqual((t.base, t.inc, t.iva), (D("100000.00"), D("8000.00"), D("0")))
        para_llevar = nueva_venta(self.punto, self.cajero, canal=Venta.Canal.LLEVAR, mesa="Cliente")
        agregar(para_llevar, vino)
        t = calcular(para_llevar)
        self.assertEqual((t.base, t.inc, t.iva), (D("100000.00"), D("0"), D("19000.00")))
        # Sin lista para domicilio: precio de la carta, con la regla de IVA del canal
        dom = nueva_venta(self.punto, self.cajero, canal=Venta.Canal.DOMICILIO, mesa="Cliente")
        linea = agregar(dom, vino)
        self.assertEqual((linea.precio_unitario, linea.tarifa_inc, linea.tarifa_iva), (D("108000"), D("0"), D("19")))
        # Grupo 1 del SIMPLE: sin impuesto en ningún canal
        vino.impuesto_mesa = vino.impuesto_llevar = vino.impuesto_domicilio = "NIN"
        vino.tarifa_inc = vino.tarifa_iva = D("0")
        vino.full_clean()
        vino.save()
        self.assertEqual(agregar(nueva_venta(self.punto, self.cajero, mesa="Mesa 3"), vino).tarifa_inc, D("0"))
        # Validaciones
        vino.impuesto_llevar = "IVA"
        with self.assertRaises(ValidationError):
            vino.full_clean()  # pide la tarifa de IVA
        self.gaseosa.tarifa_inc, self.gaseosa.tarifa_iva = D("8"), D("19")
        with self.assertRaises(ValidationError):
            self.gaseosa.full_clean()  # las dos tarifas sin decir qué canal cobra cuál

    def test_propina_modificable_y_solo_restaurante(self):
        v = nueva_venta(self.punto, self.cajero)
        agregar(v, self.gyoza, 1, [self.o_caja.id])
        v.propina_modo, v.propina_valor = Modo.VALOR, D("2000")
        self.assertEqual(calcular(v).propina, D("2000"))
        v.propina_modo, v.propina_valor = Modo.PORCENTAJE, D("5")
        self.assertEqual(calcular(v).propina, D("740"))  # 5 % de 14.805,56, al peso
        v.propina_modo = Modo.NINGUNO
        self.assertEqual(calcular(v).total, D("15990"))
        self.punto.es_restaurante = False
        self.punto.save()
        v.propina_modo, v.propina_valor = Modo.PORCENTAJE, None
        self.assertEqual(calcular(Venta.objects.get(pk=v.pk)).propina, 0)

    def test_recargo_de_domicilio(self):
        v = nueva_venta(self.punto, self.cajero, canal=Venta.Canal.DOMICILIO)
        agregar(v, self.gaseosa)
        self.assertEqual(calcular(v).recargo_domicilio, D("3000"))
        v.recargo_modo, v.recargo_valor = Modo.PORCENTAJE, D("10")
        self.assertEqual(calcular(v).recargo_domicilio, D("500"))  # 10 % de la base 5.000
        mesa = nueva_venta(self.punto, self.cajero)
        agregar(mesa, self.gaseosa)
        self.assertEqual(calcular(mesa).recargo_domicilio, 0)

    def test_domicilio_propio_o_de_tercero(self):
        from pos.servicios import informe_turno
        propio = CuentaPUC.objects.create(empresa=self.emp, codigo="41459501", nombre="Servicio de domicilio")
        self.punto.cuenta_domicilio_propio = self.punto.cuenta_ingresos  # 4140: válida
        self.punto.full_clean()
        self.punto.cuenta_domicilio_propio = self.punto.cuenta_propinas  # 28: no es ingreso propio
        with self.assertRaises(ValidationError):
            self.punto.full_clean()
        self.punto.cuenta_domicilio_propio = propio
        self.punto.save()
        pago = lambda: [{"forma": "EFE", "valor": "20000", "forma_pago": self.fp_efectivo}]
        tercero = nueva_venta(self.punto, self.cajero, canal=Venta.Canal.DOMICILIO)  # por defecto: tercero
        agregar(tercero, self.gaseosa)
        tercero, _, _ = cerrar(tercero, pago(), self.cajero)
        cuentas = {m.cuenta.codigo: m.credito for m in tercero.asiento.select_related("cuenta") if m.credito}
        self.assertEqual(cuentas["28150502"], D("3000"))
        mio = nueva_venta(self.punto, self.cajero, canal=Venta.Canal.DOMICILIO)
        mio.domicilio_por = "PRO"  # el mismo restaurante también despacha con su domiciliario
        mio.save()
        agregar(mio, self.gaseosa)
        mio, _, _ = cerrar(mio, pago(), self.cajero)
        cuentas = {m.cuenta.codigo: m.credito for m in mio.asiento.select_related("cuenta") if m.credito}
        self.assertEqual((cuentas["41459501"], "28150502" in cuentas), (D("3000"), False))
        r = informe_turno(self.turno)["resumen"]
        self.assertEqual((r["recargos_domicilio_propio"], r["recargos_domicilio_terceros"]), (D("3000"), D("3000")))

    def test_selecciones_obligatorias_maximo_y_precio(self):
        v = nueva_venta(self.punto, self.cajero)
        with self.assertRaises(ErrorPOS):
            agregar(v, self.gyoza)  # falta la caja, obligatoria
        with self.assertRaises(ErrorPOS):
            agregar(v, self.gaseosa, 1, [self.o_caja.id])  # no es selección de la gaseosa
        agregar(v, self.gyoza, 1, [self.o_caja.id, self.o_salsa.id])
        self.assertEqual(calcular(v).bruto, D("18150"))  # la salsa sube el precio; la caja no

    def test_comandas_a_la_impresora_de_cada_categoria(self):
        v = nueva_venta(self.punto, self.cajero)
        agregar(v, self.gyoza, 2, [self.o_caja.id])
        agregar(v, self.gaseosa)
        comandas = {c.impresora.nombre: [l.descripcion for l in c.lineas.all()] for c in enviar_comandas(v)}
        self.assertEqual(comandas, {"Cocina caliente": ["GYOZA DE CAMARON"], "Bar": ["Gaseosa"]})
        self.assertEqual(cola_impresion(self.bar).count(), 1)
        self.assertEqual(enviar_comandas(v), [])  # lo ya enviado no se repite
        with self.assertRaises(ValidationError):
            RutaImpresion(punto_venta=self.punto, categoria=self.bebidas, impresora=self.salida).full_clean()

    def test_cierre_con_pagos_combinados_dian_asiento_y_consumo(self):
        v = nueva_venta(self.punto, self.cajero)
        agregar(v, self.gyoza, 1, [self.o_caja.id])
        with self.assertRaises(ErrorPOS):
            cerrar(v, [{"forma": "EFE", "valor": "10000", "forma_pago": self.fp_efectivo}], self.cajero)
        with self.assertRaisesMessage(ErrorPOS, "crédito o débito"):  # la franquicia no sirve: solo crédito o débito
            cerrar(v, [{"forma": "TAR", "valor": "20000", "tipo": "Visa", "referencia": "1", "forma_pago": self.fp_tarjeta}], self.cajero)
        with self.assertRaises(ErrorPOS):  # la tarjeta no da cambio
            cerrar(v, [{"forma": "TAR", "valor": "20000", "tipo": "Débito", "referencia": "1", "forma_pago": self.fp_tarjeta}], self.cajero)
        v, t, avisos = cerrar(v, [
            {"forma": "TAR", "valor": "10000", "tipo": "credito", "referencia": "004512", "forma_pago": self.fp_tarjeta},
            {"forma": "EFE", "valor": "10000", "forma_pago": self.fp_efectivo},
        ], self.cajero)
        self.assertEqual((v.numero, v.estado, v.cude), ("POS1", "ENV", "cude-prueba-POS1"))
        self.assertEqual(v.cambio, D("2529"))  # cambio sin centavos
        self.assertEqual(avisos, [])
        asiento = {(m.cuenta.codigo): (m.debito, m.credito) for m in v.asiento.select_related("cuenta")}
        self.assertEqual(asiento["11050501"], (D("7471"), 0))  # efectivo menos el cambio
        self.assertEqual(asiento["11100501"], (D("10000"), 0))
        self.assertEqual(asiento["41400501"], (0, D("14805.56")))
        self.assertEqual(asiento["24950501"], (0, D("1184.44")))
        self.assertEqual(asiento["28150501"], (0, D("1481")))  # la propina no es ingreso
        self.assertEqual(asiento["61400501"], (D("5700"), 0))  # 80 g de camarón $4.800 + caja $900
        debitos = sum(m.debito for m in v.asiento.all())
        self.assertEqual(debitos, sum(m.credito for m in v.asiento.all()))
        consumo = {c.producto.producto.nombre: c.cantidad for c in v.consumos.select_related("producto__producto")}
        self.assertEqual(consumo, {"Camarón tigre": D("0.0800"), "Caja de sushi": D("1.0000")})
        with self.assertRaises(ErrorPOS):
            agregar(v, self.gaseosa)

    @override_settings(POS_ENVIADOR="pos.dian.EnviadorPendiente")
    def test_sin_conector_dian_queda_en_cola(self):
        v = nueva_venta(self.punto, self.cajero)
        agregar(v, self.gaseosa)
        v, _, _ = cerrar(v, [{"forma": "EFE", "valor": "5900", "forma_pago": self.fp_efectivo}], self.cajero)
        self.assertEqual(v.estado, "CER")
        self.assertIn("En cola", v.respuesta_dian)

    def test_turno_arqueo_ciego_y_alerta(self):
        with self.assertRaises(ErrorPOS):
            abrir_turno(self.punto, self.cajero)
        v = nueva_venta(self.punto, self.cajero)
        agregar(v, self.gaseosa)
        cerrar(v, [{"forma": "EFE", "valor": "10000", "forma_pago": self.fp_efectivo}], self.cajero)  # 5.900 con propina: cambio 4.100
        movimiento_caja(self.turno, "RET", D("20000"), "Pago de hielo", self.cajero)
        with self.assertRaises(ErrorPOS):
            movimiento_caja(self.turno, "RET", D("1000"), " ", self.cajero)
        abierta = nueva_venta(self.punto, self.cajero)
        with self.assertRaises(ErrorPOS):
            cerrar_turno(self.turno, D("85500"))  # hay una pre-cuenta abierta
        abierta.delete()
        t = cerrar_turno(self.turno, D("85500"), "Faltan 400")  # 100.000 + 10.000 − 4.100 − 20.000
        self.assertEqual((t.efectivo_esperado, t.diferencia), (D("85900"), D("-400")))
        viejo = abrir_turno(self.punto, User.objects.create_user("otro"))
        Turno.objects.filter(pk=viejo.pk).update(abierto=timezone.now() - timedelta(days=74))
        self.assertEqual(list(turnos_vencidos(self.emp)), [viejo])
        self.assertEqual(nueva_venta(self.punto, User.objects.get(username="otro")).turno, viejo)
        with self.assertRaises(ErrorPOS):
            nueva_venta(self.punto, User.objects.create_user("sin_turno"))

    def test_jornada_segun_horario_del_punto(self):
        from datetime import time
        from pos.servicios import cierre_programado
        self.punto.hora_apertura, self.punto.hora_cierre = time(11), time(2)  # cierra a las 2 a. m. del día siguiente
        self.punto.save()
        local = timezone.localtime().replace(hour=12, minute=0, second=0, microsecond=0)
        Turno.objects.filter(pk=self.turno.pk).update(abierto=local)
        self.turno.refresh_from_db()
        esperado = (local + timedelta(days=1)).replace(hour=3)  # 2 a. m. + 1 hora de gracia
        self.assertEqual(cierre_programado(self.turno), esperado)
        Turno.objects.filter(pk=self.turno.pk).update(abierto=local - timedelta(days=1))
        self.assertEqual(list(turnos_vencidos(self.emp)), [self.turno])  # ayer no se cerró
        madrugada = local.replace(hour=1)  # abrió a la 1 a. m.: es la jornada de ayer
        Turno.objects.filter(pk=self.turno.pk).update(abierto=madrugada)
        self.turno.refresh_from_db()
        self.assertEqual(cierre_programado(self.turno), madrugada.replace(hour=3))

    def test_informe_final_de_caja_y_auditoria(self):
        from pos.servicios import informe_turno, recibir_turno, revisar_turno
        v = nueva_venta(self.punto, self.cajero, mesa="Mesa 1")
        agregar(v, self.gaseosa)
        cerrar(v, [{"forma": "EFE", "valor": "10000", "forma_pago": self.fp_efectivo}], self.cajero)
        v2 = nueva_venta(self.punto, self.cajero, mesa="Mesa 2")
        agregar(v2, self.gaseosa)
        cerrar(v2, [{"forma": "TAR", "tipo": "Débito", "referencia": "123", "valor": "5900", "forma_pago": self.fp_efectivo}],
               self.cajero)
        Venta.objects.filter(pk=v2.pk).update(estado=Venta.Estado.RECHAZADA)  # la DIAN rechaza, pero se cobró
        movimiento_caja(self.turno, "RET", D("20000"), "Pago de hielo", self.cajero)
        with self.assertRaises(ErrorPOS):
            revisar_turno(self.turno, self.cajero)  # sigue abierto
        cerrar_turno(self.turno, D("85500"))
        i = informe_turno(self.turno)
        self.assertEqual((i["resumen"]["cantidad"], i["resumen"]["rechazadas_dian"]), (2, 1))
        self.assertEqual(i["resumen"]["total"], D("11800"))
        self.assertEqual({(f["forma"], f["tipo"]): f["valor"] for f in i["formas_pago"]},
                         {("Efectivo", ""): D("10000"), ("Tarjeta", "Débito"): D("5900")})
        self.assertEqual((i["arqueo"]["esperado"], i["arqueo"]["diferencia"], i["arqueo"]["retiros"]),
                         (D("85900"), D("-400"), D("20000")))
        self.assertEqual(i["movimientos"][0]["motivo"], "Pago de hielo")
        with self.assertRaises(ErrorPOS):
            recibir_turno(self.turno, self.cajero)  # contabilidad recibe después del administrador
        with self.assertRaises(ErrorPOS):
            revisar_turno(self.turno, self.cajero)  # con diferencia exige explicación
        revisar_turno(self.turno, self.cajero, "Faltante descontado al cajero")
        recibir_turno(self.turno, self.cajero)
        self.assertEqual(Turno.objects.get(pk=self.turno.pk).estado, Turno.Estado.CONTABILIZADO)

    def test_numero_de_la_resolucion_solo_al_pagar(self):
        from pos.servicios import tomar_numero
        v1 = nueva_venta(self.punto, self.cajero, mesa="Mesa 1")
        v2 = nueva_venta(self.punto, self.cajero, mesa="Mesa 2")
        agregar(v1, self.gaseosa)
        agregar(v2, self.gaseosa)
        self.assertEqual((v1.numero, v2.numero), ("", ""))  # las pre-cuentas no consumen numeración
        v2, _, _ = cerrar(v2, [{"forma": "EFE", "valor": "5900", "forma_pago": self.fp_efectivo}], self.cajero)
        v1, _, _ = cerrar(v1, [{"forma": "EFE", "valor": "5900", "forma_pago": self.fp_efectivo}], self.cajero)
        self.assertEqual((v2.numero, v1.numero, v1.resolucion), ("POS1", "POS2", self.res_pos))
        self.res_pos.consecutivo_actual = 4950
        self.res_pos.save()
        self.assertIn("quedan 49 números", tomar_numero(self.punto)[2])
        self.res_pos.consecutivo_actual = 5000
        self.res_pos.save()
        v3 = nueva_venta(self.punto, self.cajero)
        agregar(v3, self.gaseosa)
        with self.assertRaisesMessage(ErrorPOS, "Se agotó el rango"):
            cerrar(v3, [{"forma": "EFE", "valor": "5900", "forma_pago": self.fp_efectivo}], self.cajero)
        self.res_pos.consecutivo_actual, self.res_pos.vigencia_hasta = 0, timezone.localdate() - timedelta(days=1)
        self.res_pos.save()
        with self.assertRaisesMessage(ErrorPOS, "no está vigente"):
            cerrar(v3, [{"forma": "EFE", "valor": "5900", "forma_pago": self.fp_efectivo}], self.cajero)
        self.punto.resolucion = None
        with self.assertRaisesMessage(ErrorPOS, "no tiene resolución"):
            tomar_numero(self.punto)

    def test_mesa_se_ocupa_con_la_primera_orden_y_se_libera_al_pagar(self):
        from pos.models import Mesa, Zona
        from pos.servicios import abrir_mesa, mesas, quitar
        terraza = Zona.objects.create(punto_venta=self.punto, nombre="Terraza")
        m5 = Mesa.objects.create(punto_venta=self.punto, nombre="Mesa 5", zona=terraza, capacidad=4)
        self.assertEqual(mesas(self.punto), [(m5, None)])
        v = abrir_mesa(m5, self.cajero, self.gaseosa, personas=3)
        self.assertEqual((v.personas, v.mesa, v.lineas.count()), (3, "Mesa 5", 1))
        with self.assertRaisesMessage(ErrorPOS, "ya está ocupada"):
            abrir_mesa(m5, self.cajero, self.gaseosa)
        with self.assertRaises(ErrorPOS):  # la selección obligatoria se valida antes de ocupar la mesa
            abrir_mesa(Mesa.objects.create(punto_venta=self.punto, nombre="Mesa 6"), self.cajero, self.gyoza)
        self.assertFalse(Venta.objects.filter(mesa="Mesa 6").exists())
        self.assertIsNone(quitar(v, v.lineas.first().id))  # sin órdenes, la mesa queda libre
        self.assertEqual(mesas(self.punto)[0][1], None)
        v = abrir_mesa(m5, self.cajero, self.gaseosa, personas=2)
        cerrar(v, [{"forma": "EFE", "valor": "5900", "forma_pago": self.fp_efectivo}], self.cajero)
        self.assertIn((m5, None), mesas(self.punto))  # pagó: libre

    def test_factura_electronica_sin_inventario(self):
        from empresas.models import TipoComprobante

        self.punto.facturacion, self.punto.maneja_inventario, self.punto.es_restaurante = "FE", False, False
        self.punto.tipo_comprobante = TipoComprobante.objects.create(empresa=self.emp, clase="POS", codigo_programa="20",
                                                                     nombre="POS")
        with self.assertRaises(ValidationError):
            self.punto.full_clean()  # factura electrónica con comprobante POS
        self.punto.tipo_comprobante = TipoComprobante.objects.create(empresa=self.emp, clase="FV", codigo_programa="1",
                                                                     nombre="Factura de venta")
        with self.assertRaises(ValidationError):
            self.punto.full_clean()  # factura electrónica con resolución de POS
        self.punto.resolucion = self.res_fe
        self.punto.full_clean()
        self.punto.save()
        v = nueva_venta(self.punto, self.cajero)
        agregar(v, self.gyoza, 1, [self.o_caja.id])
        v, t, _ = cerrar(v, [{"forma": "EFE", "valor": "15990", "forma_pago": self.fp_efectivo}], self.cajero)
        self.assertEqual((t.propina, v.consumos.count(), v.numero), (0, 0, "FE1"))
        self.assertFalse(v.asiento.filter(cuenta__codigo__startswith="6140").exists())

    def test_cuenta_de_propinas_debe_ser_28(self):
        self.punto.cuenta_propinas = self.punto.cuenta_ingresos
        with self.assertRaises(ValidationError):
            self.punto.full_clean()


@override_settings(POS_ENVIADOR="pos.dian.EnviadorFalso")
class POSApiTest(TestCase):
    def setUp(self):
        POSTest.setUp(self)
        P.usuario("caja", self.org, accesos=[(self.emp, "AUX")])
        self.c = P.cliente("caja", self.emp)

    def test_flujo_completo_por_api(self):
        carta = self.c.get("/api/pos/carta/").data
        self.assertEqual(len(carta["items"]), 2)
        punto = carta["puntos"][0]["id"]
        self.assertEqual(self.c.post("/api/pos/ventas/", {"punto": punto}, format="json").status_code, 400)  # sin turno
        self.c.post("/api/pos/turnos/abrir/", {"punto": punto, "base_inicial": 50000}, format="json")
        v = self.c.post("/api/pos/ventas/", {"punto": punto, "mesa": "Mesa 2"}, format="json").data
        r = self.c.post(f"/api/pos/ventas/{v['id']}/agregar/", {"item": self.gyoza.id, "opciones": []}, format="json")
        self.assertIn("Elija una opción", r.data["error"])
        r = self.c.post(f"/api/pos/ventas/{v['id']}/agregar/", {"item": self.gyoza.id, "opciones": [self.o_caja.id]},
                        format="json")
        self.assertEqual(r.data["totales"]["total"], D("17471"))
        r = self.c.post(f"/api/pos/ventas/{v['id']}/ajustar/", {"propina_modo": "NO"}, format="json")
        self.assertEqual(r.data["totales"]["total"], D("15990"))
        self.assertEqual(self.c.post(f"/api/pos/ventas/{v['id']}/comandas/").data[0]["impresora"], "Cocina caliente")
        cola = self.c.get(f"/api/pos/impresoras/{self.caliente.id}/cola/").data
        self.assertEqual(cola[0]["lineas"][0]["selecciones"], ["Caja"])
        self.c.post(f"/api/pos/comandas/{cola[0]['id']}/impresa/")
        self.assertEqual(self.c.get(f"/api/pos/impresoras/{self.caliente.id}/cola/").data, [])
        r = self.c.post(f"/api/pos/ventas/{v['id']}/cerrar/",
                        {"pagos": [{"forma": "EFE", "valor": "20000", "forma_pago": self.fp_efectivo.id}]}, format="json")
        self.assertEqual((r.data["estado"], r.data["cambio"]), ("ENV", D("4010.00")))

    def test_panel_de_cocina(self):
        punto = self.punto.id
        self.c.post("/api/pos/turnos/abrir/", {"punto": punto}, format="json")
        v = self.c.post("/api/pos/ventas/", {"punto": punto, "mesa": "Mesa 7"}, format="json").data
        self.c.post(f"/api/pos/ventas/{v['id']}/agregar/", {"item": self.gyoza.id, "opciones": [self.o_caja.id]}, format="json")
        self.c.post(f"/api/pos/ventas/{v['id']}/comandas/")
        d = self.c.get(f"/api/pos/cocina/?zona={self.caliente.id}").data
        self.assertEqual((len(d["comandas"]), d["comandas"][0]["mesa"], d["comandas"][0]["estado_nombre"]), (1, "Mesa 7", "Nueva"))
        self.assertEqual(d["comandas"][0]["lineas"][0]["selecciones"], ["Caja"])
        self.assertIn("Cocina caliente", [z["nombre"] for z in d["zonas"]])
        cid = d["comandas"][0]["id"]
        self.assertEqual(self.c.post(f"/api/pos/comandas/{cid}/avanzar/").data["estado"], "IMP")
        self.assertEqual(self.c.post(f"/api/pos/comandas/{cid}/avanzar/").data["estado"], "LIS")
        self.assertEqual(self.c.get("/api/pos/cocina/tiempos/").data[0]["comandas"], 1)
        self.assertEqual(self.c.post(f"/api/pos/comandas/{cid}/avanzar/").data["estado"], "ENT")
        self.assertEqual(self.c.get("/api/pos/cocina/").data["comandas"], [])
        self.assertIn("entregada", self.c.post(f"/api/pos/comandas/{cid}/avanzar/").data["error"])

    def test_estado_de_caja_y_quitar_linea(self):
        punto = self.punto.id
        e = self.c.get(f"/api/pos/puntos/{punto}/estado/").data
        self.assertEqual((e["turno"], e["cuentas"]), (None, []))
        self.c.post("/api/pos/turnos/abrir/", {"punto": punto}, format="json")
        v = self.c.post("/api/pos/ventas/", {"punto": punto, "mesa": "Mesa 5"}, format="json").data
        r = self.c.post(f"/api/pos/ventas/{v['id']}/agregar/", {"item": self.gyoza.id, "opciones": [self.o_caja.id]},
                        format="json").data
        e = self.c.get(f"/api/pos/puntos/{punto}/estado/").data
        self.assertIsNotNone(e["turno"])
        self.assertEqual((e["cuentas"][0]["mesa"], e["cuentas"][0]["pendientes_cocina"]), ("Mesa 5", 1))
        self.assertEqual(e["cuentas"][0]["total"], D("17471"))
        linea = r["lineas"][0]["id"]
        self.c.post(f"/api/pos/ventas/{v['id']}/agregar/", {"item": self.gyoza.id, "opciones": [self.o_caja.id]}, format="json")
        self.c.post(f"/api/pos/ventas/{v['id']}/comandas/")
        r = self.c.post(f"/api/pos/ventas/{v['id']}/quitar/", {"linea": linea}, format="json")
        self.assertIn("ya se envió a cocina", r.data["error"])
        r = self.c.post(f"/api/pos/ventas/{v['id']}/agregar/", {"item": self.gyoza.id, "opciones": [self.o_caja.id]},
                        format="json").data
        r = self.c.post(f"/api/pos/ventas/{v['id']}/quitar/", {"linea": r["lineas"][-1]["id"]}, format="json")
        self.assertEqual(len(r.data["lineas"]), 2)
        otra = P.empresa(self.org, "901000777", modulos=["POS"])
        P.usuario("ajeno", self.org, accesos=[(otra, "AUX")])
        self.assertEqual(P.cliente("ajeno", otra).get(f"/api/pos/puntos/{punto}/estado/").status_code, 404)

    def test_informe_y_auditoria_por_api(self):
        punto = self.punto.id
        t = self.c.post("/api/pos/turnos/abrir/", {"punto": punto, "base_inicial": 0}, format="json").data
        v = self.c.post("/api/pos/ventas/", {"punto": punto}, format="json").data
        self.c.post(f"/api/pos/ventas/{v['id']}/agregar/", {"item": self.gyoza.id, "opciones": [self.o_caja.id]}, format="json")
        self.assertEqual(self.c.get(f"/api/pos/turnos/{t['id']}/informe/").status_code, 403)  # arqueo ciego
        self.assertEqual(self.c.get("/api/pos/turnos/").status_code, 403)  # el auxiliar no audita
        self.c.post(f"/api/pos/ventas/{v['id']}/cerrar/",
                    {"pagos": [{"forma": "EFE", "valor": "20000", "forma_pago": self.fp_efectivo.id}]}, format="json")
        r = self.c.post(f"/api/pos/turnos/{t['id']}/cerrar/", {"efectivo_contado": "17471"}, format="json").data
        self.assertEqual((r["arqueo"]["diferencia"], r["resumen"]["cantidad"]), (D("0"), 1))
        self.assertEqual(self.c.get(f"/api/pos/turnos/{t['id']}/informe/").status_code, 200)  # ya cerró
        self.assertEqual(self.c.post(f"/api/pos/turnos/{t['id']}/revisar/").status_code, 403)
        P.usuario("jefe", self.org, admin_org=True)
        jefe = P.cliente("jefe", self.emp)
        self.assertEqual(jefe.get("/api/pos/turnos/?estado=CER").data[0]["id"], t["id"])
        self.assertEqual(jefe.post(f"/api/pos/turnos/{t['id']}/recibir/").status_code, 400)  # falta revisión
        self.assertEqual(jefe.post(f"/api/pos/turnos/{t['id']}/revisar/").data["turno"]["estado"], "REV")
        P.usuario("conta", self.org, accesos=[(self.emp, "CON")])
        r = P.cliente("conta", self.emp).post(f"/api/pos/turnos/{t['id']}/recibir/").data
        self.assertEqual(r["turno"]["estado"], "CON")

    def test_mapa_de_mesas_por_api(self):
        from pos.models import Mesa
        m = Mesa.objects.create(punto_venta=self.punto, nombre="Mesa 1", capacidad=4)
        punto = self.punto.id
        self.c.post("/api/pos/turnos/abrir/", {"punto": punto}, format="json")
        r = self.c.post("/api/pos/ventas/", {"punto": punto, "mesa_id": m.id, "personas": 3}, format="json")
        self.assertIn("primera orden", r.data["error"])
        v = self.c.post("/api/pos/ventas/", {"punto": punto, "mesa_id": m.id, "personas": 3, "item": self.gaseosa.id},
                        format="json").data
        self.assertEqual((v["mesa_id"], v["personas"], len(v["lineas"])), (m.id, 3, 1))
        e = self.c.get(f"/api/pos/puntos/{punto}/estado/").data
        self.assertEqual((e["mesas"][0]["cuenta"]["id"], e["mesas"][0]["cuenta"]["personas"]), (v["id"], 3))
        r = self.c.post(f"/api/pos/ventas/{v['id']}/ajustar/", {"personas": 5}, format="json").data
        self.assertEqual(r["personas"], 5)
        r = self.c.post(f"/api/pos/ventas/{v['id']}/quitar/", {"linea": v["lineas"][0]["id"]}, format="json").data
        self.assertTrue(r["liberada"])
        self.assertIsNone(self.c.get(f"/api/pos/puntos/{punto}/estado/").data["mesas"][0]["cuenta"])

    def test_modulo_pos_requerido_y_aislamiento(self):
        solo_conta = P.empresa(self.org, "901000999", modulos=["CONT"])
        P.usuario("conta", self.org, accesos=[(solo_conta, "AUX")])
        self.assertEqual(P.cliente("conta", solo_conta).get("/api/pos/carta/").status_code, 403)
        otra = P.empresa(self.org, "901000888", modulos=["POS"])
        P.usuario("otro", self.org, accesos=[(otra, "AUX")])
        self.assertEqual(P.cliente("otro", otra).get(f"/api/pos/impresoras/{self.bar.id}/cola/").status_code, 404)


# ---------------------------------------------------------------- plataformas de domicilios
from pos import plataformas as PL  # noqa: E402


class ConectorDePrueba(PL.Conector):
    """Simula una plataforma: entrega las órdenes de ORDENES y guarda las confirmaciones."""

    ORDENES, CONFIRMADAS = [], []

    def ordenes_nuevas(self):
        return list(self.ORDENES)

    def confirmar(self, orden_id, aceptada=True, motivo=""):
        self.CONFIRMADAS.append((orden_id, aceptada))


@override_settings(POS_ENVIADOR="pos.dian.EnviadorFalso",
                   POS_CONECTORES_DOMICILIO={"RAP": "pos.tests.test_pos.ConectorDePrueba"})
class PlataformasTest(TestCase):
    def setUp(self):
        POSTest.setUp(self)
        from pos.models import IntegracionDomicilios
        self.cxc = FormaPago.objects.create(empresa=self.emp, nombre="Por cobrar a Rappi", es_credito=False,
                                            cuenta=CuentaPUC.objects.create(empresa=self.emp, codigo="13050510", nombre="Rappi"))
        self.rappi = IntegracionDomicilios.objects.create(punto_venta=self.punto, plataforma="RAP", id_tienda="9001",
                                                          secreto_credenciales="RAPPI_CAJA1", forma_pago=self.cxc)
        self.gaseosa.codigo = "BEB001"
        self.gaseosa.save()
        ConectorDePrueba.ORDENES, ConectorDePrueba.CONFIRMADAS = [], []

    def orden(self, id_, *lineas, **kw):
        return PL.OrdenExterna(id=id_, lineas=[PL.LineaExterna(*l) for l in lineas], **kw)

    def test_orden_pagada_en_la_app_se_factura(self):
        # Rappi cobra más caro que la carta: se factura lo que pagó el cliente
        o = self.orden("R-77", ("cm056", 1, D("18000"), "Gyoza", ["Caja", "Sin ajonjolí"]), ("BEB001", 2, D("6000")),
                       cliente="Laura", total=D("30000"))
        v, nueva, avisos = PL.recibir_orden(self.rappi, o, self.cajero)
        self.assertTrue(nueva)
        self.assertEqual(avisos, [])
        v.refresh_from_db()
        self.assertEqual((v.canal, v.domicilio_por, v.estado, v.numero, v.total), ("DOM", "TER", "ENV", "POS1", D("30000")))
        self.assertEqual((v.propina, v.recargo_domicilio), (0, 0))  # el domicilio lo cobra la plataforma
        gyoza = v.lineas.get(item=self.gyoza)
        self.assertEqual([s.opcion.nombre for s in gyoza.selecciones.all()], ["Caja"])  # la caja descuenta inventario
        self.assertEqual(gyoza.observaciones, "Sin ajonjolí")
        self.assertFalse(v.lineas.filter(comanda__isnull=True).exists())  # ya salió a cocina
        pago = v.pagos.get()
        self.assertEqual((pago.forma, pago.tipo, pago.referencia, pago.forma_pago), ("LIN", "Rappi", "R-77", self.cxc))
        self.assertEqual(v.asiento.get(cuenta__codigo="13050510").debito, D("30000"))
        self.assertEqual(PL.recibir_orden(self.rappi, o, self.cajero)[1], False)  # nunca dos veces
        self.assertEqual(Venta.objects.filter(orden_externa="R-77").count(), 1)

    def test_sincronizar_rechaza_lo_que_no_cruza(self):
        ConectorDePrueba.ORDENES = [
            self.orden("R-1", ("BEB001", 1, D("5400"))),
            self.orden("R-2", ("XYZ999", 1, D("9000"))),  # SKU que no está en la carta
            self.orden("R-3", ("BEB001", 1, D("5400")), total=D("9999")),
        ]
        r = PL.sincronizar(self.rappi, self.cajero)
        self.assertEqual((r["recibidas"], r["repetidas"], len(r["rechazadas"])), (2, 0, 1))
        self.assertIn("XYZ999", r["rechazadas"][0])
        self.assertIn("reporta $9.999", r["avisos"][0])
        self.assertEqual(ConectorDePrueba.CONFIRMADAS, [("R-1", True), ("R-2", False), ("R-3", True)])
        self.assertEqual(PL.sincronizar(self.rappi, self.cajero)["repetidas"], 2)
        self.rappi.refresh_from_db()
        self.assertIsNotNone(self.rappi.ultima_sincronizacion)

    def test_sin_turno_o_sin_cuenta_por_cobrar(self):
        self.rappi.forma_pago = None
        self.rappi.save()
        v, _, avisos = PL.recibir_orden(self.rappi, self.orden("R-9", ("BEB001", 1, D("5400"))), self.cajero)
        self.assertEqual(v.estado, "ABI")  # queda para cobrarla en caja
        self.assertIn("falta la cuenta por cobrar", avisos[0])
        v.delete()
        cerrar_turno(self.turno, D("100000"))
        with self.assertRaisesMessage(ErrorPOS, "No hay un turno abierto"):
            PL.recibir_orden(self.rappi, self.orden("R-10", ("BEB001", 1, D("5400"))), self.cajero)

    @override_settings(POS_CONECTORES_DOMICILIO={})
    def test_api_y_conector_pendiente(self):
        P.usuario("caja", self.org, accesos=[(self.emp, "AUX")])
        c = P.cliente("caja", self.emp)
        lista = c.get("/api/pos/plataformas/").data
        self.assertEqual((lista[0]["plataforma"], lista[0]["lista_para_cobrar"]), ("Rappi", True))
        r = c.post(f"/api/pos/plataformas/{self.rappi.id}/sincronizar/")
        self.assertIn("aún no está activa", r.data["error"])
        otra = P.empresa(self.org, "901000555", modulos=["POS"])
        P.usuario("ajeno", self.org, accesos=[(otra, "AUX")])
        self.assertEqual(P.cliente("ajeno", otra).post(f"/api/pos/plataformas/{self.rappi.id}/sincronizar/").status_code, 404)


@override_settings(POS_ENVIADOR="pos.dian.EnviadorFalso")
class ConfiguracionPOSTest(TestCase):
    def setUp(self):
        POSTest.setUp(self)
        P.usuario("jefe", self.org, admin_org=True)
        self.c = P.cliente("jefe", self.emp)
        self.sede = self.punto.sede

    def test_permisos_y_catalogos(self):
        P.usuario("aux", self.org, accesos=[(self.emp, "AUX")])
        self.assertEqual(P.cliente("aux", self.emp).get("/api/pos/config/puntos/").status_code, 403)
        cat = self.c.get("/api/pos/config/catalogos/").data
        self.assertIn("28150501 Propinas para terceros", [x["nombre"] for x in cat["cuentas"]])
        self.assertEqual([x["id"] for x in cat["tipo_documento"]], ["01", "20"])
        self.assertEqual(self.c.get("/api/pos/config/otra-cosa/").status_code, 404)

    def test_punto_de_venta_con_validaciones(self):
        cuentas = {c.codigo: c.id for c in CuentaPUC.objects.filter(empresa=self.emp)}
        r = self.c.post("/api/pos/config/puntos/", {"nombre": "Terraza", "sede": self.sede.id, "facturacion": "POS",
                                                     "cuenta_propinas": cuentas["41400501"]}, format="json")
        self.assertIn("cuenta 28", str(r.data["cuenta_propinas"]))  # la propina no es ingreso propio
        otra = P.empresa(self.org, "901000555", modulos=["POS"])
        ajena = CuentaPUC.objects.create(empresa=otra, codigo="28150501", nombre="De otra empresa")
        r = self.c.post("/api/pos/config/puntos/", {"nombre": "Terraza", "sede": self.sede.id, "cuenta_propinas": ajena.id},
                        format="json")
        self.assertIn("No existe en esta empresa", str(r.data["cuenta_propinas"]))
        r = self.c.post("/api/pos/config/puntos/", {"nombre": "Terraza", "sede": self.sede.id, "facturacion": "POS",
                                                     "cuenta_propinas": cuentas["28150501"], "hora_apertura": "11:00",
                                                     "hora_cierre": "02:00"}, format="json")
        self.assertEqual(r.status_code, 201)
        nuevo = r.data["id"]
        # Resolución: el emisor se crea solo; la de factura electrónica no sirve a un punto POS
        hoy = timezone.localdate()
        base = {"numero_resolucion": "18764000000099", "fecha_resolucion": hoy, "desde": 1, "hasta": 1000,
                "vigencia_desde": hoy, "vigencia_hasta": hoy + timedelta(days=365)}
        fe = self.c.post("/api/pos/config/resoluciones/", {**base, "tipo_documento": "01", "prefijo": "FE"}, format="json").data
        r = self.c.patch(f"/api/pos/config/puntos/{nuevo}/", {"resolucion": fe["id"]}, format="json")
        self.assertIn("tipo de documento", str(r.data["resolucion"]))
        pos = self.c.post("/api/pos/config/resoluciones/", {**base, "tipo_documento": "20", "prefijo": "TZ"}, format="json").data
        self.assertEqual(pos["consecutivo_actual"], 0)
        r = self.c.patch(f"/api/pos/config/puntos/{nuevo}/", {"resolucion": pos["id"]}, format="json")
        self.assertEqual(r.data["resolucion"], pos["id"])

    def test_sedes_y_bodegas_desde_la_app(self):
        """Una empresa nueva crea su sede y bodega aquí y con eso ya crea el punto (sin resolución por ahora)."""
        s = self.c.post("/api/pos/config/sedes/", {"nombre": "Wine Bar", "centro_costo": "02", "municipio": "11001"},
                        format="json")
        self.assertEqual(s.status_code, 201, s.data)
        self.assertEqual(self.c.post("/api/pos/config/sedes/", {"nombre": "Otra", "centro_costo": "02"},
                                     format="json").status_code, 400)  # centro de costo repetido
        b = self.c.post("/api/pos/config/bodegas/", {"sede": s.data["id"], "nombre": "Bodega bar", "codigo_programa": "B2"},
                        format="json")
        self.assertEqual(b.status_code, 201, b.data)
        otra = P.empresa(self.org, "901000556", modulos=["POS"])
        ajena = otra.sedes.create(nombre="Ajena", centro_costo="99")
        r = self.c.post("/api/pos/config/bodegas/", {"sede": ajena.id, "nombre": "X", "codigo_programa": "X"}, format="json")
        self.assertIn("No existe en esta empresa", str(r.data["sede"]))
        self.assertNotIn(ajena.id, [x["id"] for x in self.c.get("/api/pos/config/sedes/").data])
        r = self.c.post("/api/pos/config/puntos/", {"nombre": "Divino", "sede": s.data["id"], "bodega": b.data["id"],
                                                     "facturacion": "POS"}, format="json")
        self.assertEqual((r.status_code, r.data["resolucion"]), (201, None))

    def test_mesas_carta_y_borrado(self):
        z = self.c.post("/api/pos/config/zonas/", {"punto_venta": self.punto.id, "nombre": "Terraza"}, format="json").data
        m = self.c.post("/api/pos/config/mesas/", {"punto_venta": self.punto.id, "zona": z["id"], "nombre": "T1",
                                                   "capacidad": 6}, format="json")
        self.assertEqual(m.status_code, 201)
        otro = PuntoVenta.objects.create(empresa=self.emp, sede=self.sede, nombre="Barra")
        r = self.c.post("/api/pos/config/mesas/", {"punto_venta": otro.id, "zona": z["id"], "nombre": "B1"}, format="json")
        self.assertIn("mismo punto", str(r.data))
        self.assertEqual(len(self.c.get(f"/api/pos/config/mesas/?punto_venta={self.punto.id}").data), 1)
        r = self.c.patch(f"/api/pos/config/carta/{self.gaseosa.id}/", {"precio": "5800", "favorito": True}, format="json")
        self.assertEqual((r.data["precio"], r.data["favorito"]), ("5800.00", True))
        self.assertEqual(self.c.delete(f"/api/pos/config/mesas/{m.data['id']}/").status_code, 204)
        v = nueva_venta(self.punto, self.cajero)
        agregar(v, self.gaseosa)
        r = self.c.delete(f"/api/pos/config/carta/{self.gaseosa.id}/")
        self.assertIn("Desactívelo", r.data["error"])
        otra = P.empresa(self.org, "901000666", modulos=["POS"])
        P.usuario("jefe2", P.org("Otra firma", "900777777"), admin_org=True)
        self.assertEqual(P.cliente("jefe2", otra).get(f"/api/pos/config/carta/{self.gaseosa.id}/").status_code, 404)
