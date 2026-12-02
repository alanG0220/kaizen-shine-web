"""
Copiar parametrización entre empresas (como World Office: muchas empresas, bases
que no se mezclan, pero la parametrización se puede copiar).

Se copia CONFIGURACIÓN, nunca movimientos: ni documentos, ni causaciones, ni actividad.

Partes que se pueden copiar:
- puc:          plan de cuentas
- comprobantes: tipos de comprobante (FC, NC, ND, DS, CC)
- impuestos:    impuestos y retenciones con su cuenta
- formas_pago:  formas de pago con su cuenta
- sedes:        sedes/centros de costo y bodegas (estructura vacía)
- productos:    productos activados del catálogo maestro (con unidad de compra y factor);
                el código en el programa contable no se copia
- reglas:       reglas de proveedores; llegan como PROPUESTA y el contador
                de la empresa destino debe aprobarlas.

Las cuentas se emparejan por código. El `id_externo` (ID en SIIGO/World Office)
NO se copia: cada empresa tiene sus propios IDs en el programa contable.
Por defecto no reemplaza nada existente: solo agrega lo que falta.
"""
from dataclasses import dataclass, field

from django.db import transaction

from terceros.models import ReglaTercero

from .models import (
    Bodega, CuentaPUC, Empresa, FormaPago, Impuesto, Sede, TipoComprobante,
    es_admin_org, es_cliente, es_plataforma, organizacion_de,
)

PARTES = ["puc", "comprobantes", "impuestos", "formas_pago", "sedes", "productos", "reglas"]


class CopiaNoPermitida(Exception):
    pass


@dataclass
class ResultadoCopia:
    creados: dict = field(default_factory=dict)
    omitidos: dict = field(default_factory=dict)
    avisos: list = field(default_factory=list)

    def sumar(self, parte, creado):
        d = self.creados if creado else self.omitidos
        d[parte] = d.get(parte, 0) + 1


def origenes_permitidos(usuario):
    """Empresas desde las que el usuario puede copiar: las de su organización y las plantillas públicas."""
    if es_plataforma(usuario):
        return Empresa.objects.all()
    if es_cliente(usuario):
        return Empresa.objects.none()  # el usuario cliente no ve otras empresas
    org = organizacion_de(usuario)
    return Empresa.objects.filter(organizacion=org) | Empresa.objects.filter(es_plantilla=True, plantilla_publica=True)


def validar(usuario, origen, destino):
    if origen.pk == destino.pk:
        raise CopiaNoPermitida("El origen y el destino son la misma empresa.")
    if destino.es_plantilla and not (es_plataforma(usuario) or es_admin_org(usuario)):
        raise CopiaNoPermitida("Solo un administrador puede modificar una plantilla.")
    if not (es_plataforma(usuario) or es_admin_org(usuario)):
        raise CopiaNoPermitida("Solo administradores pueden copiar parametrización.")
    if not es_plataforma(usuario):
        org = organizacion_de(usuario)
        if destino.organizacion_id != org.id:
            raise CopiaNoPermitida("La empresa destino no es de su organización.")
        if not origenes_permitidos(usuario).filter(pk=origen.pk).exists():
            raise CopiaNoPermitida("No tiene acceso a la empresa origen.")


@transaction.atomic
def copiar(origen: Empresa, destino: Empresa, partes=None, usuario=None, reemplazar=False) -> ResultadoCopia:
    if usuario is not None:
        validar(usuario, origen, destino)
    partes = [p for p in (partes or PARTES) if p in PARTES]
    r = ResultadoCopia()
    cuentas = {}  # código → cuenta en destino

    def cuenta_destino(c):
        if c is None:
            return None
        if c.codigo not in cuentas:
            cuentas[c.codigo] = CuentaPUC.objects.filter(empresa=destino, codigo=c.codigo).first()
            if cuentas[c.codigo] is None:
                r.avisos.append(f"La cuenta {c.codigo} no existe en el destino; copie también el PUC.")
        return cuentas[c.codigo]

    if "puc" in partes:
        for c in CuentaPUC.objects.filter(empresa=origen):
            obj, creado = CuentaPUC.objects.get_or_create(
                empresa=destino, codigo=c.codigo, defaults={"nombre": c.nombre, "movimiento": c.movimiento}
            )
            if not creado and reemplazar:
                obj.nombre, obj.movimiento = c.nombre, c.movimiento
                obj.save()
            r.sumar("puc", creado)

    if "sedes" in partes:
        for s in Sede.objects.filter(empresa=origen).prefetch_related("bodegas"):
            sede, creado = Sede.objects.get_or_create(
                empresa=destino, centro_costo=s.centro_costo, defaults={"nombre": s.nombre, "municipio": s.municipio}
            )
            r.sumar("sedes", creado)
            for b in s.bodegas.all():
                _, bc = Bodega.objects.get_or_create(
                    sede=sede, codigo_programa=b.codigo_programa, defaults={"nombre": b.nombre}
                )
                r.sumar("bodegas", bc)

    if "comprobantes" in partes:
        for t in TipoComprobante.objects.filter(empresa=origen):
            datos = {
                "nombre": t.nombre, "pide_centro_costo": t.pide_centro_costo,
                "centro_costo_obligatorio": t.centro_costo_obligatorio,
                "consecutivo_automatico": t.consecutivo_automatico, "por_defecto": t.por_defecto, "activo": t.activo,
                **{c: getattr(t, c) for c in TipoComprobante.OPCIONES_COPIABLES},
            }
            obj, creado = TipoComprobante.objects.get_or_create(
                empresa=destino, clase=t.clase, codigo_programa=t.codigo_programa, defaults=datos
            )
            if not creado and reemplazar:
                TipoComprobante.objects.filter(pk=obj.pk).update(**datos)
            r.sumar("comprobantes", creado)

    if "impuestos" in partes:
        for i in Impuesto.objects.filter(empresa=origen):
            datos = {
                "porcentaje": i.porcentaje, "por_valor": i.por_valor, "cuenta": cuenta_destino(i.cuenta),
                "cuenta_ventas": cuenta_destino(i.cuenta_ventas),
                "cuenta_devolucion_ventas": cuenta_destino(i.cuenta_devolucion_ventas),
                "cuenta_devolucion_compras": cuenta_destino(i.cuenta_devolucion_compras),
                "concepto": i.concepto, "municipio": i.municipio, "clave_legal": i.clave_legal,
                "predeterminado": i.predeterminado, "activo": i.activo,
            }
            obj, creado = Impuesto.objects.get_or_create(empresa=destino, tipo=i.tipo, nombre=i.nombre, defaults=datos)
            if not creado and reemplazar:
                Impuesto.objects.filter(pk=obj.pk).update(**datos)
            r.sumar("impuestos", creado)

    if "formas_pago" in partes:
        for f in FormaPago.objects.filter(empresa=origen):
            _, creado = FormaPago.objects.get_or_create(
                empresa=destino, nombre=f.nombre,
                defaults={"cuenta": cuenta_destino(f.cuenta), "es_credito": f.es_credito, "por_defecto": f.por_defecto},
            )
            r.sumar("formas_pago", creado)

    if "productos" in partes:
        from inventario.models import ProductoEmpresa, catalogo_visible

        visibles = catalogo_visible(destino.organizacion)
        for pe in ProductoEmpresa.objects.filter(empresa=origen, activo=True, producto__in=visibles):
            _, creado = ProductoEmpresa.objects.get_or_create(
                empresa=destino, producto=pe.producto,
                defaults={
                    "unidad_compra": pe.unidad_compra, "factor_conversion": pe.factor_conversion,
                    "cuenta_inventario": cuenta_destino(pe.cuenta_inventario),
                    "cuenta_costo": cuenta_destino(pe.cuenta_costo),
                },
            )
            r.sumar("productos", creado)

    if "reglas" in partes:
        for g in ReglaTercero.objects.filter(empresa=origen).select_related("cuenta", "tercero"):
            cuenta = cuenta_destino(g.cuenta)
            if cuenta is None:
                r.sumar("reglas", False)
                continue
            _, creado = ReglaTercero.objects.get_or_create(
                empresa=destino, tercero=g.tercero, tipo_item=g.tipo_item,
                defaults={
                    "cuenta": cuenta, "concepto_retencion": g.concepto_retencion,
                    "mueve_inventario": g.mueve_inventario,
                    "estado": ReglaTercero.Estado.PROPUESTA,  # el contador del destino la aprueba
                },
            )
            r.sumar("reglas", creado)

    if usuario is not None:
        from actividad.models import registrar

        registrar(usuario, "regla", empresa=destino,
                  detalle=f"Copió parametrización desde {origen.razon_social}: {', '.join(partes)}")
    return r
