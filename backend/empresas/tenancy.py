"""
Aislamiento entre empresas (multiempresa en una base central operada por Kaizen).

Regla: toda petición de la API que lea o escriba datos de una empresa debe traer
el encabezado `X-Empresa: <id>`. El backend valida que el usuario tenga acceso a
esa empresa y TODAS las consultas se limitan a ella. No existe una consulta de la
API que devuelva datos de dos empresas a la vez (salvo el reporte global de
productividad para administradores de Kaizen).
"""
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission

from .models import Acceso, Empresa, empresas_de, es_admin_org, es_cliente, es_plataforma

ENCABEZADO = "HTTP_X_EMPRESA"


def empresa_activa(request, obligatoria=True):
    cache = getattr(request, "_empresa_activa", "sin-calcular")
    if cache != "sin-calcular":
        if cache is None and obligatoria:
            raise ValidationError({"error": "Seleccione una empresa (encabezado X-Empresa)."})
        return cache
    valor = request.META.get(ENCABEZADO, "").strip()
    empresa = None
    # El usuario cliente siempre trabaja en su empresa, aunque no envíe el encabezado.
    if not valor and es_cliente(request.user):
        valor = str(request.user.perfil.empresa_cliente_id)
    if valor:
        if not valor.isdigit():
            raise ValidationError({"error": "X-Empresa inválido"})
        # 404 (no 403) para no revelar que la empresa existe
        empresa = empresas_de(request.user).filter(pk=int(valor), activa=True).first()
        if empresa is None:
            raise NotFound("Empresa no encontrada")
    request._empresa_activa = empresa
    if empresa is None and obligatoria:
        raise ValidationError({"error": "Seleccione una empresa (encabezado X-Empresa)."})
    return empresa


def rol_en(request, empresa):
    if es_plataforma(request.user) or es_admin_org(request.user):
        return "ADM"
    if es_cliente(request.user):
        return "CLI"
    a = Acceso.objects.filter(usuario=request.user, empresa=empresa).first()
    return a.rol if a else None


class ConEmpresaActiva(BasePermission):
    """Exige usuario autenticado y empresa activa válida."""

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        empresa_activa(request)
        return True


class PorEmpresaMixin:
    """Para ViewSets: limita el queryset a la empresa activa (campo `empresa` por defecto)."""

    campo_empresa = "empresa"
    permission_classes = [ConEmpresaActiva]

    def get_queryset(self):
        qs = super().get_queryset()
        return qs.filter(**{self.campo_empresa: empresa_activa(self.request)})


__all__ = ["empresa_activa", "rol_en", "ConEmpresaActiva", "PorEmpresaMixin", "Empresa"]
