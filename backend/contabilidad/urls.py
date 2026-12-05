from django.urls import path

from . import api

urlpatterns = [
    path("api/contabilidad/", api.resumen),
    path("api/contabilidad/cuentas/", api.cuentas),
    path("api/contabilidad/terceros/", api.terceros),
    path("api/contabilidad/comprobantes/", api.comprobantes),
    path("api/contabilidad/comprobantes/<int:pk>/", api.comprobante),
    path("api/contabilidad/comprobantes/<int:pk>/anular/", api.anular),
    path("api/contabilidad/periodos/", api.periodo),
    path("api/contabilidad/pendientes/reintentar/", api.reintentar),
    path("api/contabilidad/balance/", api.balance),
    path("api/contabilidad/auxiliar/", api.auxiliar),
    path("api/contabilidad/importar/plan/", api.importar_plan),
    path("api/contabilidad/importar/saldos/", api.importar_saldos),
    path("api/contabilidad/migrar-wo/", api.migrar_wo),
    path("api/contabilidad/cartera/", api.cartera),
    path("api/contabilidad/recaudos/", api.recaudos),
    path("api/contabilidad/recaudos/preparar/", api.recaudos_preparar),
    path("api/contabilidad/recaudos/abono/", api.recaudos_abono),
    path("api/contabilidad/plan/", api.plan),
    path("api/contabilidad/plan/aplicar/", api.plan_aplicar),
    path("api/contabilidad/plan/auxiliar/", api.plan_auxiliar),
    path("api/contabilidad/plan/activar/", api.plan_activar),
    path("api/contabilidad/activos/", api.activos),
    path("api/contabilidad/activos/sugerencia/", api.activos_sugerencia),
    path("api/contabilidad/activos/depreciar/", api.activos_depreciar),
    path("api/contabilidad/activos/cuadre/", api.activos_cuadre),
    path("api/contabilidad/activos/importar/", api.activos_importar),
    path("api/contabilidad/activos/<int:pk>/", api.activo),
    path("api/contabilidad/activos/<int:pk>/baja/", api.activo_baja),
]
