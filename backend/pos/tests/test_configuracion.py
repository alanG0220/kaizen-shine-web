"""Configuración del POS: el formulario manda vacíos los números de «Más opciones». Datos ficticios."""
from django.test import TestCase

from config import pruebas as P
from empresas.models import Sede


class PuntoConCamposVaciosTest(TestCase):
    def test_guarda_con_propina_y_recargo_vacios(self):
        org = P.org()
        e = P.empresa(org, "900333444")
        P.usuario("conta", org, accesos=[(e, "CON")])
        sede = Sede.objects.filter(empresa=e).first() or Sede.objects.create(empresa=e, nombre="Sede ficticia")
        r = P.cliente("conta", e).post("/api/pos/config/puntos/", {
            "nombre": "Caja ficticia", "sede": sede.id, "facturacion": "POS", "propina_sugerida": None, "recargo_domicilio": "",
            "hora_apertura": None, "hora_cierre": None, "activo": True}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(str(r.data["propina_sugerida"]), "10.00")
