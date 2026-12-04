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
    path("api/contabilidad/plan/", api.plan),
    path("api/contabilidad/plan/aplicar/", api.plan_aplicar),
    path("api/contabilidad/plan/auxiliar/", api.plan_auxiliar),
    path("api/contabilidad/plan/activar/", api.plan_activar),
]
