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
    path("api/nomina/periodos/", api.periodos),
    path("api/nomina/periodos/<int:pk>/", api.periodo),
    path("api/nomina/periodos/<int:pk>/novedades/", api.novedades),
    path("api/nomina/periodos/<int:pk>/liquidar/", api.liquidar),
    path("api/nomina/periodos/<int:pk>/aprobar/", api.aprobar),
    path("api/nomina/novedades/<int:pk>/", api.novedad),
    path("api/nomina/liquidaciones/<int:pk>/", api.desprendible),
]
