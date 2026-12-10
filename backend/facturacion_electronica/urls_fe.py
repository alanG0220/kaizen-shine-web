from django.urls import path

from . import api_fe as api

urlpatterns = [
    path("api/fe/", api.resumen),
    path("api/fe/credenciales/", api.credenciales),
    path("api/fe/resoluciones/", api.resolucion),
    path("api/fe/ambiente/", api.ambiente),
    path("api/fe/set-pruebas/", api.set_pruebas),
    path("api/fe/documentos/<int:pk>/consultar/", api.consultar),
    path("api/fe/documentos/<int:pk>/reenviar/", api.reenviar),
    path("api/fe/documentos/<int:pk>/xml/", api.xml),
    path("api/fe/documentos/<int:pk>/nota/", api.nota),
    path("api/fe/conceptos/", api.conceptos),
    path("api/fe/cuentas/", api.cuentas),
    path("api/fe/facturas/", api.factura),
    path("api/fe/documentos-soporte/", api.documento_soporte),
    path("api/fe/clientes/", api.clientes),
]
