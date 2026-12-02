from django.db import transaction

from .models import ProductoEmpresa, catalogo_visible


@transaction.atomic
def activar(empresa, productos=(), grupos=(), activo=True):
    """
    Activa (o desactiva) productos del catálogo en una empresa.
    `grupos` activa todos los productos del grupo y sus subgrupos.
    Solo se pueden activar productos visibles para la organización de la empresa.
    Desactivar no borra: conserva códigos e historial.
    """
    visibles = catalogo_visible(empresa.organizacion)
    qs = visibles.filter(pk__in=list(productos))
    if grupos:
        qs = qs | visibles.filter(grupo_id__in=list(grupos)) | visibles.filter(grupo__padre_id__in=list(grupos))
    creados = cambiados = 0
    for p in qs.distinct():
        pe, creado = ProductoEmpresa.objects.get_or_create(empresa=empresa, producto=p, defaults={"activo": activo})
        if creado:
            creados += 1
        elif pe.activo != activo:
            pe.activo = activo
            pe.save(update_fields=["activo"])
            cambiados += 1
    return {"activados_nuevos": creados if activo else 0, "cambiados": cambiados}
