from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from actividad import api as actividad
from pos import configuracion as pos_config
from empresas import api as empresas_api
from facturacion_electronica.radian import lote_radian
from inventario import api as inventario_api
from pos import api as pos_api
from seguridad import api as seguridad_api
from tareas import api as tareas_api
from publico.api import contacto, indicadores
from documentos import api
from tareas import catalogo as tareas_catalogo
from tareas import expediente as tareas_expediente
from tareas import portal as tareas_portal
from tareas import programadas as tareas_programadas
from tareas import fichas as tareas_fichas
from tributario import api as tributario_api
from terceros.api_importar import importar as terceros_importar
from empresas import plataforma

admin.site.site_header = "Kaizen Causación — Administración"
admin.site.site_title = "Kaizen Causación"
# El panel de administración es solo para los operadores de la plataforma (Kaizen).
admin.site.has_permission = lambda request: request.user.is_active and request.user.is_superuser
# Y exige el segundo factor, igual que la app
from seguridad.admin_login import LoginAdminConSegundoFactor  # noqa: E402

admin.site.login_form = LoginAdminConSegundoFactor
admin.site.login_template = "admin/login_kaizen.html"

router = DefaultRouter()
router.register("documentos", api.DocumentoViewSet, basename="documento")
router.register("terceros", api.TerceroViewSet, basename="tercero")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/plataforma/", plataforma.resumen),
    path("api/plataforma/organizaciones/", plataforma.crear_organizacion),
    path("api/plataforma/organizaciones/<int:pk>/", plataforma.editar_organizacion),
    path("api/plataforma/empresas/", plataforma.crear_empresa),
    path("api/plataforma/empresas/modulos/", plataforma.modulos_en_bloque),
    path("api/plataforma/empresas/<int:pk>/", plataforma.editar_empresa),
    path("api/plataforma/rut/", plataforma.leer_rut),
    path("api/plataforma/usuarios/", plataforma.crear_usuario),
    path("api/plataforma/usuarios/<int:pk>/", plataforma.editar_usuario),
    path("api/publico/contacto/", contacto),
    path("api/publico/indicadores/", indicadores),
    path("api/auth/login/", actividad.EntrarView.as_view()),
    path("api/auth/salir/", actividad.salir),
    path("api/actividad/latido/", actividad.latido),
    path("api/actividad/evento/", actividad.evento),
    path("api/actividad/productividad/", actividad.reporte_productividad),
    path("api/auth/refresh/", TokenRefreshView.as_view()),
    path("api/auth/2fa/", seguridad_api.estado),
    path("api/auth/2fa/verificar/", seguridad_api.verificar),
    path("api/auth/2fa/iniciar/", seguridad_api.iniciar),
    path("api/auth/2fa/activar/", seguridad_api.activar),
    path("api/auth/2fa/desactivar/", seguridad_api.desactivar),
    path("api/seguridad/respaldo/", seguridad_api.descargar_respaldo),
    path("api/tributario/alarmas/", tributario_api.alarmas),
    path("api/tributario/novedades/", tributario_api.novedades),
    path("api/tributario/novedades/<int:pk>/", tributario_api.novedad),
    path("api/tributario/tarifas/", tributario_api.tarifas),
    path("api/tributario/tablas/", tributario_api.tablas),
    path("api/tributario/tablas/<int:pk>/", tributario_api.tabla),
    path("api/tributario/tablas/<int:pk>/validar/", tributario_api.tabla_validar),
    path("api/tributario/tablas/<int:pk>/nueva-version/", tributario_api.tabla_nueva_version),
    path("api/tributario/tablas/<int:pk>/<str:tipo>/", tributario_api.tabla_fila),
    path("api/tributario/tablas/<int:pk>/<str:tipo>/<int:fila>/", tributario_api.tabla_fila),
    path("api/terceros/importar/", terceros_importar),
    path("api/seguridad/respaldos/", seguridad_api.respaldos_automaticos),
    path("api/seguridad/respaldos/<str:nombre>/", seguridad_api.descargar_automatico),
    path("api/interno/respaldos/", seguridad_api.ejecutar_respaldos),
    path("api/interno/correos-diarios/", tareas_programadas.correos_diarios),
    path("api/yo/", api.yo),
    path("api/documentos/cargar/", api.cargar),
    path("api/documentos/causar-pendientes/", api.causar_pendientes),
    path("api/documentos/aprobar-lote/", api.aprobar_lote),
    path("api/documentos/<int:pk>/causacion/", api.causacion),
    path("api/documentos/<int:pk>/aprobar/", api.aprobar_documento),
    path("api/cuentas/", api.cuentas),
    path("api/dian/sincronizar/", api.sincronizar_dian),
    path("api/dian/traer-xml/", api.traer_xml_certificado),
    path("api/radian/lote/", lote_radian),
    path("api/parametrizacion/origenes/", empresas_api.origenes),
    path("api/parametrizacion/copiar/", empresas_api.copiar_parametrizacion),
    path("api/parametrizacion/auditoria-impuestos/", empresas_api.auditoria_impuestos),
    path("api/parametrizacion/tipos-documento/", empresas_api.tipos_documento),
    path("api/parametrizacion/predeterminados/", empresas_api.crear_predeterminados),
    path("api/inventario/catalogo/", inventario_api.catalogo),
    path("api/inventario/activar/", inventario_api.activar_productos),
    path("api/inventario/importar-materias-primas/", inventario_api.importar_materias_primas),
    path("api/inventario/recetas/", inventario_api.recetas),
    path("api/inventario/importar-recetas/", inventario_api.importar_recetas),
    path("api/inventario/importar-saldos-wo/", inventario_api.importar_saldos_wo),
    path("api/inventario/recetas/<int:pk>/costeo/", inventario_api.costeo_receta),
    path("api/inventario/produccion/", inventario_api.ordenes_produccion),
    path("api/inventario/produccion/<int:pk>/<str:paso>/", inventario_api.ejecutar_orden),
    path("api/inventario/ensamble/", inventario_api.ensamble),
    path("api/inventario/existencias/", inventario_api.existencias),
    path("api/inventario/informes/", inventario_api.informes_costos),
    path("api/inventario/abc/", inventario_api.abc),
    path("api/inventario/tomas/", inventario_api.tomas),
    path("api/inventario/tomas/<int:pk>/", inventario_api.toma),
    path("api/inventario/tomas/<int:pk>/<str:paso>/", inventario_api.toma),
    path("api/tareas/", tareas_api.lista),
    path("api/tareas/resumen/", tareas_api.resumen),
    path("api/tareas/generar/", tareas_api.generar),
    path("api/tareas/importar/", tareas_api.importar),
    path("api/tareas/calendario/", tareas_api.calendario),
    path("api/tareas/avisos/", tareas_api.avisos),
    path("api/tareas/clientes/", tareas_fichas.lista),
    path("api/tareas/tableros/", tareas_catalogo.tableros),
    path("api/tareas/tableros/<int:pk>/", tareas_catalogo.tablero),
    path("api/tareas/obligaciones/", tareas_catalogo.obligaciones),
    path("api/tareas/obligaciones/<int:pk>/", tareas_catalogo.obligacion),
    path("api/tareas/clientes/<int:pk>/", tareas_fichas.detalle),
    path("api/tareas/clientes/<int:pk>/manual/", tareas_expediente.manual),
    path("api/tareas/clientes/<int:pk>/manual/importar/", tareas_expediente.importar_manual),
    path("api/tareas/clientes/<int:pk>/seguimiento/", tareas_expediente.seguimiento),
    path("api/tareas/seguimiento/<int:pk>/", tareas_expediente.seguimiento_cumplido),
    path("api/tareas/clientes/carpetas/", tareas_expediente.carpetas),
    path("api/tareas/clientes/<int:pk>/rutina/", tareas_expediente.rutina),
    path("api/tareas/rutina/<int:pk>/", tareas_expediente.paso_hecho),
    path("api/tareas/entregas/<int:pk>/", tareas_expediente.entrega_recibida),
    path("api/tareas/entregas/recordatorios/", tareas_expediente.recordatorios),
    path("api/tareas/clientes/<int:pk>/informe/", tareas_expediente.informe),
    path("api/tareas/clientes/<int:pk>/informes/", tareas_expediente.informes),
    path("api/tareas/clientes/<int:pk>/soportes/", tareas_portal.soportes_de_cliente),
    path("api/tareas/soportes/<int:pk>/", tareas_portal.soporte_revisado),
    path("api/portal/", tareas_portal.resumen),
    path("api/portal/soportes/", tareas_portal.subir),
    path("api/portal/soportes/<int:pk>/archivo/", tareas_portal.archivo),
    path("api/portal/mensajes/", tareas_portal.mensaje),
    path("api/portal/informes/<str:periodo>/", tareas_portal.informe),
    path("api/tareas/<int:pk>/", tareas_api.cambiar),
    path("api/tareas/<int:pk>/revisar/", tareas_api.revisar),
    path("api/tareas/<int:pk>/comentarios/", tareas_api.comentarios),
    path("api/pos/carta/", pos_api.carta),
    path("api/pos/config/catalogos/", pos_config.catalogos),
    path("api/pos/config/carta/importar/", pos_config.carta_importar),
    path("api/pos/config/carta/desde-recetas/", pos_config.carta_desde_recetas),
    path("api/pos/config/carta/plantilla/", pos_config.carta_plantilla),
    path("api/pos/config/resoluciones-dian/", pos_config.resoluciones_sincronizar),
    path("api/pos/config/<str:nombre>/", pos_config.recurso),
    path("api/pos/config/<str:nombre>/<int:pk>/", pos_config.recurso_detalle),
    path("api/pos/plataformas/", pos_api.plataformas),
    path("api/pos/plataformas/<int:pk>/sincronizar/", pos_api.sincronizar_plataforma),
    path("api/pos/puntos/<int:pk>/estado/", pos_api.estado),
    path("api/pos/turnos/abrir/", pos_api.abrir_turno),
    path("api/pos/turnos/", pos_api.turnos),
    path("api/pos/turnos/<int:pk>/cerrar/", pos_api.cerrar_turno),
    path("api/pos/turnos/<int:pk>/informe/", pos_api.informe_turno),
    path("api/pos/turnos/<int:pk>/revisar/", pos_api.revisar_turno),
    path("api/pos/turnos/<int:pk>/recibir/", pos_api.recibir_turno),
    path("api/pos/turnos/<int:pk>/movimiento/", pos_api.movimiento_caja),
    path("api/pos/ventas/", pos_api.nueva_venta),
    path("api/pos/ventas/<int:pk>/", pos_api.venta),
    path("api/pos/ventas/<int:pk>/agregar/", pos_api.agregar),
    path("api/pos/ventas/<int:pk>/quitar/", pos_api.quitar),
    path("api/pos/ventas/<int:pk>/ajustar/", pos_api.ajustar),
    path("api/pos/ventas/<int:pk>/comandas/", pos_api.enviar_comandas),
    path("api/pos/ventas/<int:pk>/cerrar/", pos_api.cerrar_venta),
    path("api/pos/impresoras/<int:pk>/cola/", pos_api.cola_impresion),
    path("api/pos/comandas/<int:pk>/impresa/", pos_api.comanda_impresa),
    path("api/pos/cocina/", pos_api.panel_cocina),
    path("api/pos/cocina/tiempos/", pos_api.tiempos_cocina),
    path("api/pos/comandas/<int:pk>/avanzar/", pos_api.comanda_avanzar),
    path("api/", include(router.urls)),
    path("salud/", lambda r: JsonResponse({"ok": True})),
]

# Nómina (en su propio archivo de rutas)
from nomina.urls import urlpatterns as rutas_nomina  # noqa: E402

urlpatterns += rutas_nomina

# Facturación electrónica propia (en su propio archivo de rutas)
from facturacion_electronica.urls_fe import urlpatterns as rutas_fe  # noqa: E402

urlpatterns += rutas_fe

# Contabilidad (en su propio archivo de rutas)
from contabilidad.urls import urlpatterns as rutas_contabilidad  # noqa: E402

urlpatterns += rutas_contabilidad

from crm.urls import urlpatterns as rutas_crm  # noqa: E402
from cobros.urls import urlpatterns as rutas_cobros  # noqa: E402
from empresas.api_tablero import tablero as tablero_empresa, tablero_contador, tablero_rol  # noqa: E402

urlpatterns += rutas_crm + rutas_cobros + [path("api/tablero/", tablero_empresa), path("api/tableros/", tablero_rol),
                                              path("api/tableros/contador/", tablero_contador)]
