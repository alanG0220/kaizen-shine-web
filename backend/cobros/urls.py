from django.urls import path

from . import api

urlpatterns = [
    path("api/cobros/", api.cobros),
    path("api/cobros/configuracion/", api.configuracion),
    path("api/cobros/precios/", api.precios),
    path("api/cobros/mios/", api.mios),
    path("api/cobros/<int:pk>/", api.cobro),
    path("api/cobros/<int:pk>/reportar/", api.reportar),
]
