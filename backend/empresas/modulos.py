"""
Módulos comerciales del programa.

Kaizen vende por módulos: un cliente puede tener solo POS, otro solo contabilidad u
otro solo nómina. Cada empresa tiene activados los módulos que contrató (con fecha de
inicio y fin opcional) y la API rechaza lo que no está activo. El catálogo es datos:
un módulo nuevo se agrega aquí y en `tipos_documento.py` se le asignan sus documentos.
"""
from dataclasses import dataclass

from rest_framework.permissions import BasePermission


@dataclass(frozen=True)
class Modulo:
    codigo: str
    nombre: str
    descripcion: str


CONTABILIDAD = "CONT"
FACTURACION = "FACT"
POS = "POS"
NOMINA = "NOM"
COSTOS = "COST"

CATALOGO = [
    Modulo(CONTABILIDAD, "Contabilidad",
           "Causación de compras desde la DIAN con reglas e IA, documento soporte, egresos, notas contables, "
           "eventos RADIAN y exportación a SIIGO / World Office."),
    Modulo(FACTURACION, "Facturación electrónica",
           "Facturas de venta, exportación, notas crédito y débito, cotizaciones, remisiones y recibos de caja."),
    Modulo(POS, "Punto de venta (POS)",
           "Documento equivalente electrónico POS para restaurantes y comercio; funciona solo o con los demás módulos."),
    Modulo(NOMINA, "Nómina",
           "Liquidación, nómina electrónica, notas de ajuste, seguridad social (PILA) y prestaciones."),
    Modulo(COSTOS, "Costos e inventario",
           "Catálogo de productos, bodegas, recetas, producción, traslados, mermas y costo teórico vs. real."),
]

POR_CODIGO = {m.codigo: m for m in CATALOGO}
CHOICES = [(m.codigo, m.nombre) for m in CATALOGO]


def activos(empresa, fecha=None):
    """Códigos de los módulos vigentes de la empresa en la fecha (hoy por defecto)."""
    from django.utils import timezone

    from .models import ModuloEmpresa

    hoy = fecha or timezone.localdate()
    qs = ModuloEmpresa.objects.filter(empresa=empresa, activo=True, desde__lte=hoy)
    return {m.modulo for m in qs if m.hasta is None or m.hasta >= hoy}


def activar(empresa, *codigos, desde=None, hasta=None):
    from django.utils import timezone

    from .models import ModuloEmpresa

    for codigo in codigos:
        ModuloEmpresa.objects.update_or_create(
            empresa=empresa, modulo=codigo,
            defaults={"activo": True, "desde": desde or timezone.localdate(), "hasta": hasta},
        )


def ConModulo(codigo):
    """Permiso DRF: la empresa activa debe tener el módulo contratado y vigente."""

    class _ConModulo(BasePermission):
        message = f"La empresa no tiene activo el módulo {POR_CODIGO[codigo].nombre}."

        def has_permission(self, request, view):
            from .tenancy import empresa_activa

            return codigo in activos(empresa_activa(request))

    _ConModulo.__name__ = f"ConModulo{codigo}"
    return _ConModulo


def agregar(empresa, codigos):
    """Agrega módulos a una empresa sin quitar los que ya tiene (reactiva los desactivados). Devuelve los nuevos."""
    from django.utils import timezone

    from .models import ModuloEmpresa

    hoy, nuevos = timezone.localdate(), []
    for c in sorted(set(codigos)):
        me, creado = ModuloEmpresa.objects.get_or_create(empresa=empresa, modulo=c)
        if creado:
            nuevos.append(c)
        elif not me.activo:
            me.activo, me.desde, me.hasta = True, hoy, None
            me.save()
            nuevos.append(c)
    return nuevos


def quitar(empresa, codigos):
    from django.utils import timezone

    hoy = timezone.localdate()
    for me in empresa.modulos.filter(activo=True, modulo__in=list(codigos)):
        me.activo, me.hasta = False, hoy
        me.save()
