from django.urls import path

from . import api

urlpatterns = [
    path("api/nomina/", api.resumen),
    path("api/nomina/configuracion/", api.configuracion),
    path("api/nomina/empleados/leer-adres/", api.leer_adres),
    path("api/nomina/empleados/importar/", api.importar_empleados),
    path("api/nomina/empleados/", api.empleados),
    path("api/nomina/empleados/<int:pk>/", api.empleado),
    path("api/nomina/empleados/<int:pk>/contrato/", api.contrato_empleado),
    path("api/nomina/empleados/<int:pk>/liquidacion-contrato/", api.liquidacion_contrato),
    path("api/nomina/prestaciones/", api.prestaciones),
    path("api/nomina/contratos/", api.contratos),
    path("api/nomina/periodos/", api.periodos),
    path("api/nomina/periodos/<int:pk>/", api.periodo),
    path("api/nomina/periodos/<int:pk>/novedades/", api.novedades),
    path("api/nomina/periodos/<int:pk>/liquidar/", api.liquidar),
    path("api/nomina/periodos/<int:pk>/aprobar/", api.aprobar),
    path("api/nomina/periodos/<int:pk>/pdf/", api.nomina_pdf),
    path("api/nomina/periodos/<int:pk>/enviar-desprendibles/", api.enviar_desprendibles),
    path("api/nomina/periodos/<int:pk>/archivo-pago/", api.archivo_pago_nomina),
    path("api/nomina/liquidaciones/<int:pk>/pdf/", api.desprendible_pdf),
    path("api/nomina/novedades/<int:pk>/", api.novedad),
    path("api/nomina/liquidaciones/<int:pk>/", api.desprendible),
]
