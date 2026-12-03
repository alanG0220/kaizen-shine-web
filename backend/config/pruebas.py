"""Ayudas para pruebas: organizaciones, usuarios y clientes de API con empresa activa."""
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from empresas.models import Acceso, Empresa, Organizacion, PerfilUsuario

CLAVE = "clave-larga-123"


def org(nombre="Kaizen", nit="900000001", **kw):
    return Organizacion.objects.create(nombre=nombre, nit=nit, slug=nombre.lower().replace(" ", "-"), **kw)


def empresa(organizacion, nit, nombre=None, programa="SIIGO", modulos=None):
    """Empresa de prueba; por defecto con todos los módulos contratados."""
    from empresas.modulos import CATALOGO, activar

    e = Empresa.objects.create(
        organizacion=organizacion, nit=nit, razon_social=nombre or f"Empresa {nit}", programa_contable=programa
    )
    activar(e, *([m.codigo for m in CATALOGO] if modulos is None else modulos))
    return e


def usuario(nombre, organizacion=None, admin_org=False, plataforma=False, accesos=(), cliente_de=None):
    u = User.objects.create_user(nombre, password=CLAVE, is_superuser=plataforma, is_staff=plataforma)
    if cliente_de is not None:
        PerfilUsuario.objects.create(usuario=u, organizacion=cliente_de.organizacion, tipo="CLI", empresa_cliente=cliente_de)
    elif organizacion is not None:
        PerfilUsuario.objects.create(usuario=u, organizacion=organizacion, admin_organizacion=admin_org)
    for e, rol in accesos:
        Acceso.objects.create(usuario=u, empresa=e, rol=rol)
    return u


def cliente(nombre, empresa=None):
    c = APIClient()
    r = c.post("/api/auth/login/", {"username": nombre, "password": CLAVE})
    if "access" not in r.data:  # pide segundo factor (plataforma): en pruebas se emite el token directo
        from rest_framework_simplejwt.tokens import RefreshToken
        r.data = {"access": str(RefreshToken.for_user(User.objects.get(username=nombre)).access_token), **r.data}
    extra = {"HTTP_AUTHORIZATION": f"Bearer {r.data['access']}"}
    if empresa is not None:
        extra["HTTP_X_EMPRESA"] = str(empresa.id)
    c.credentials(**extra)
    c.login_data = r.data
    return c
