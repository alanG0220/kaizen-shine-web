from django.urls import path

from . import api

urlpatterns = [
    path("api/crm/prospectos/", api.prospectos),
    path("api/crm/prospectos/<int:pk>/", api.prospecto),
    path("api/crm/prospectos/<int:pk>/actividad/", api.actividad),
    path("api/crm/resumen/", api.resumen),
]
