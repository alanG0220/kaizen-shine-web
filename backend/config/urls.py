from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from actividad import api as actividad
from nomina import api as nomina_api
from empresas import api as empresas_api
from facturacion_electronica.radian import lote_radian
from inventario import api as inventario_api
from pos import api as pos_api
from publico.api import contacto

from documentos import api

admin.site.site_header = "Kaizen Causación — Administración"
admin.site.site_title = "Kaizen Causación"
# El panel de administración es solo para los operadores de la plataforma (Kaizen).
admin.site.has_permission = lambda request: request.user.is_active and request.user.is_superuser

router = DefaultRouter()
router.register("documentos", api.DocumentoViewSet, basename="documento")
router.register("terceros", api.TerceroViewSet, basename="tercero")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/publico/contacto/", contacto),
    path("api/auth/login/", actividad.EntrarView.as_view()),
    path("api/auth/salir/", actividad.salir),
    path("api/actividad/latido/", actividad.latido),
    path("api/actividad/evento/", actividad.evento),
    path("api/actividad/productividad/", actividad.reporte_productividad),
    path("api/auth/refresh/", TokenRefreshView.as_view()),
    path("api/yo/", api.yo),
    path("api/documentos/cargar/", api.cargar),
    path("api/documentos/causar-pendientes/", api.causar_pendientes),
    path("api/documentos/aprobar-lote/", api.aprobar_lote),
    path("api/documentos/<int:pk>/causacion/", api.causacion),
    path("api/documentos/<int:pk>/aprobar/", api.aprobar_documento),
    path("api/cuentas/", api.cuentas),
    path("api/dian/sincronizar/", api.sincronizar_dian),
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
    path("api/inventario/recetas/<int:pk>/costeo/", inventario_api.costeo_receta),
    path("api/inventario/produccion/", inventario_api.ordenes_produccion),
    path("api/inventario/produccion/<int:pk>/<str:paso>/", inventario_api.ejecutar_orden),
    path("api/inventario/ensamble/", inventario_api.ensamble),
    path("api/inventario/existencias/", inventario_api.existencias),
    path("api/nomina/", nomina_api.resumen),
    path("api/nomina/configuracion/", nomina_api.configuracion),
    path("api/nomina/configuracion/sugerir/", nomina_api.sugerir_cuentas),
    path("api/nomina/empleados/", nomina_api.empleados),
    path("api/nomina/empleados/<int:pk>/", nomina_api.empleado),
    path("api/nomina/periodos/", nomina_api.periodos),
    path("api/nomina/periodos/<int:pk>/", nomina_api.periodo),
    path("api/nomina/periodos/<int:pk>/novedades/", nomina_api.novedades),
    path("api/nomina/periodos/<int:pk>/liquidar/", nomina_api.liquidar),
    path("api/nomina/periodos/<int:pk>/aprobar/", nomina_api.aprobar),
    path("api/nomina/novedades/<int:pk>/", nomina_api.novedad),
    path("api/nomina/liquidaciones/<int:pk>/", nomina_api.desprendible),
    path("api/pos/carta/", pos_api.carta),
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
    path("api/", include(router.urls)),
    path("salud/", lambda r: JsonResponse({"ok": True})),
]
