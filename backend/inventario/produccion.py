"""
Producción en cocina, ensambles y kárdex.

    Materias primas (1405) ──iniciar──▶ Inventario en proceso (1410) ──terminar──▶ Producto terminado (1430)
                                                                                     │
    Producto terminado + empaques (1460) ──ensamble──▶ Producto para la venta ◀──────┘   (se vende en el POS)

- El costo promedio es ponderado: cada entrada lo recalcula; cada salida sale a ese costo.
- La merma de producción no se pierde de vista: el costo unitario real = costo consumido / cantidad obtenida.
- Una preparación hecha por adelantado (salsa, masa, lasaña en porciones) tiene su producto resultado:
  las recetas y el POS descuentan ese producto, no otra vez sus ingredientes.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from empresas.models import CuentaPUC

from .models import (
    AsientoInventario, ComponenteOrden, MovimientoInventario, OrdenProduccion, ProductoEmpresa, Receta, UnidadMedida,
)
from .recetas import convertir

CERO = Decimal("0")


class ErrorProduccion(Exception):
    pass


def _n(v):
    """4,5 · 12,5"""
    return f"{Decimal(v).normalize():f}".replace(".", ",")


def _r(v):
    return Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ====================================================================== kárdex
def existencia(producto, bodega=None):
    qs = MovimientoInventario.objects.filter(producto=producto)
    if bodega is not None:
        qs = qs.filter(bodega=bodega)
    return qs.aggregate(t=Sum("cantidad"))["t"] or CERO


@transaction.atomic
def entrada(producto: ProductoEmpresa, cantidad, costo_unitario, origen, bodega=None, referencia=""):
    """Entrada al inventario; recalcula el costo promedio ponderado del producto."""
    producto = ProductoEmpresa.objects.select_for_update().get(pk=producto.pk)
    cantidad, costo_unitario = Decimal(cantidad), Decimal(costo_unitario)
    if cantidad <= 0:
        raise ErrorProduccion("La cantidad de una entrada debe ser mayor que cero.")
    saldo = existencia(producto)
    if saldo <= 0:
        promedio = costo_unitario
    else:
        promedio = (saldo * producto.costo_promedio + cantidad * costo_unitario) / (saldo + cantidad)
    producto.costo_promedio = promedio.quantize(Decimal("0.0001"))
    producto.costo_actualizado = timezone.localdate()
    producto.save(update_fields=["costo_promedio", "costo_actualizado"])
    return MovimientoInventario.objects.create(
        empresa_id=producto.empresa_id, bodega=bodega, producto=producto, origen=origen, cantidad=cantidad,
        costo_unitario=costo_unitario, costo_total=_r(cantidad * costo_unitario), referencia=referencia)


def salida(producto: ProductoEmpresa, cantidad, origen, bodega=None, referencia=""):
    """Salida al costo promedio vigente. Devuelve el movimiento (su costo_total es positivo)."""
    cantidad = Decimal(cantidad)
    producto.refresh_from_db(fields=["costo_promedio"])
    m = MovimientoInventario.objects.create(
        empresa_id=producto.empresa_id, bodega=bodega, producto=producto, origen=origen, cantidad=-cantidad,
        costo_unitario=producto.costo_promedio, costo_total=_r(cantidad * producto.costo_promedio), referencia=referencia)
    return m


# ====================================================================== recetas → productos
def explotar(receta: Receta, veces, _pila=()):
    """Productos que consume una receta hecha `veces` veces (sus subrecetas incluidas)."""
    if receta.pk in _pila:
        raise ErrorProduccion(f"La receta {receta} se usa a sí misma.")
    total = defaultdict(lambda: CERO)
    for ing in receta.ingredientes.select_related("producto__producto__unidad", "subreceta__rinde_unidad",
                                                  "subreceta__producto_resultado__producto__unidad", "unidad"):
        if ing.producto_id:
            total[ing.producto] += convertir(ing.cantidad_bruta, ing.unidad, ing.producto.producto.unidad) * veces
            continue
        sub = ing.subreceta
        if sub.producto_resultado_id:  # preparación hecha por adelantado: se descuenta del inventario
            total[sub.producto_resultado] += convertir(ing.cantidad_bruta, ing.unidad,
                                                       sub.producto_resultado.producto.unidad) * veces
        else:
            if not sub.rinde_cantidad:
                raise ErrorProduccion(f"La preparación {sub} no dice cuánto rinde.")
            rinde = convertir(sub.rinde_cantidad, sub.rinde_unidad, ing.unidad)
            for p, c in explotar(sub, veces * ing.cantidad_bruta / rinde, _pila + (receta.pk,)).items():
                total[p] += c
    return dict(total)


def veces_para(receta: Receta, cantidad, unidad: UnidadMedida):
    """Cuántas veces hay que hacer la receta para obtener `cantidad` en `unidad`."""
    if receta.rinde_cantidad and receta.rinde_unidad_id:
        return convertir(cantidad, unidad, receta.rinde_unidad) / receta.rinde_cantidad
    return Decimal(cantidad) / (receta.porciones or 1)  # plato: el resultado se mide en porciones


# ====================================================================== cuentas
NOMBRES_INVENTARIO = {"1405": "Materias primas", "1410": "Productos en proceso", "1430": "Productos terminados",
                      "1435": "Mercancías no fabricadas por la empresa", "1460": "Envases y empaques"}


def cuenta_inventario(empresa, prefijo):
    """
    La primera cuenta de movimiento activa bajo el prefijo. Si el plan solo trae la cuenta mayor (o solo la 99 de ajustes
    por inflación, inactiva), crea la subcuenta {prefijo}05 para que el asiento no quede pendiente.
    """
    c = CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=prefijo, movimiento=True, activa=True).order_by("codigo").first()
    if c:
        return c
    mayor = CuentaPUC.objects.filter(empresa=empresa, codigo=prefijo).first()
    if mayor is None or not mayor.activa:
        return None
    usados = set(CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=prefijo).values_list("codigo", flat=True))
    codigo = next((f"{prefijo}{n:02d}" for n in range(5, 99, 5) if f"{prefijo}{n:02d}" not in usados), None)
    if codigo is None:
        return None
    if mayor.movimiento:
        mayor.movimiento = False
        mayor.save(update_fields=["movimiento"])
    return CuentaPUC.objects.create(empresa=empresa, codigo=codigo, nombre=NOMBRES_INVENTARIO.get(prefijo, mayor.nombre),
                                    movimiento=True, activa=True)


def cuenta_de(producto: ProductoEmpresa):
    if producto.cuenta_inventario_id:
        return producto.cuenta_inventario
    return cuenta_inventario(producto.empresa, ProductoEmpresa.CUENTA_POR_CLASE[producto.clase])


def cuenta_proceso(empresa):
    return cuenta_inventario(empresa, "1410")


def completar_cuentas(orden):
    """Pone la cuenta a las líneas del asiento que quedaron sin ella (p. ej. el plan no tenía la subcuenta)."""
    productos = {f"{pre} {c.producto.producto.nombre}": c.producto
                 for c in orden.componentes.select_related("producto__producto") for pre in ("Consumo", "Componente")}
    nombre = orden.producto_resultado.producto.nombre
    productos[f"Entrada {nombre}"] = productos[f"Ensamble {nombre}"] = orden.producto_resultado
    for a in orden.asiento.filter(cuenta__isnull=True):
        if a.descripcion == "Inventario en proceso":
            a.cuenta = cuenta_proceso(orden.empresa)
        elif a.descripcion in productos:
            a.cuenta = cuenta_de(productos[a.descripcion])
        if a.cuenta_id:
            a.save(update_fields=["cuenta"])


@dataclass
class Resultado:
    orden: OrdenProduccion
    avisos: list = field(default_factory=list)


def _asiento(orden, etapa, debitos, creditos, avisos):
    """debitos / creditos: [(cuenta, descripción, valor)] agrupados por cuenta."""
    def agrupar(lineas):
        g = defaultdict(lambda: CERO)
        nombres = {}
        for cuenta, desc, valor in lineas:
            g[cuenta] += valor
            nombres.setdefault(cuenta, desc)
        return [(c, nombres[c], v) for c, v in g.items() if v]

    for cuenta, desc, valor in agrupar(debitos):
        if cuenta is None:
            avisos.append(f"Falta la cuenta para: {desc}.")
        AsientoInventario.objects.create(orden=orden, etapa=etapa, cuenta=cuenta, descripcion=desc, debito=_r(valor))
    for cuenta, desc, valor in agrupar(creditos):
        if cuenta is None:
            avisos.append(f"Falta la cuenta para: {desc}.")
        AsientoInventario.objects.create(orden=orden, etapa=etapa, cuenta=cuenta, descripcion=desc, credito=_r(valor))
    from contabilidad.origenes import publicar

    publicar(f"inventario.orden:{orden.pk}|{etapa}")


def _numero(empresa, prefijo):
    from empresas.models import Empresa

    Empresa.objects.select_for_update().get(pk=empresa.pk)
    n = 0
    for c in OrdenProduccion.objects.filter(empresa=empresa, numero__startswith=prefijo).values_list("numero", flat=True):
        if c[len(prefijo):].isdigit():
            n = max(n, int(c[len(prefijo):]))
    return f"{prefijo}{n + 1:04d}"


# ====================================================================== producción
@transaction.atomic
def planear(receta: Receta, cantidad, usuario=None, bodega=None, notas=""):
    """Orden de producción: cuánto del producto resultado se quiere obtener."""
    if not receta.producto_resultado_id:
        raise ErrorProduccion(f"La receta {receta} no tiene producto resultado: defínalo para producirla por adelantado.")
    resultado = receta.producto_resultado
    if resultado.clase not in ("PP", "PT"):
        raise ErrorProduccion("El producto resultado debe ser de clase producto en proceso o producto terminado.")
    cantidad = Decimal(cantidad)
    orden = OrdenProduccion.objects.create(
        empresa=receta.empresa, numero=_numero(receta.empresa, "OP"), receta=receta, producto_resultado=resultado,
        bodega=bodega, cantidad_planeada=cantidad, creada_por=usuario, notas=notas)
    veces = veces_para(receta, cantidad, resultado.producto.unidad)
    ComponenteOrden.objects.bulk_create([
        ComponenteOrden(orden=orden, producto=p, cantidad_estandar=c.quantize(Decimal("0.0001")),
                        cantidad=c.quantize(Decimal("0.0001")))
        for p, c in explotar(receta, veces).items()])
    return orden


TOLERANCIA_DESVIACION = Decimal("5")  # % sobre la receta estándar que genera aviso


@transaction.atomic
def iniciar(orden: OrdenProduccion, ajustes=None, adicionales=()):
    """
    Ejecuta la orden: saca las materias primas y las pasa a inventario en proceso.
    - ajustes = {componente_id: cantidad realmente usada} cuando el rendimiento cambia lo estándar.
    - adicionales = [(ProductoEmpresa, cantidad)] para lo que se usó y no estaba en la receta.
    Cada diferencia contra la receta estándar queda medida y, si pasa del 5 %, genera aviso.
    """
    if orden.estado != OrdenProduccion.Estado.PLANEADA:
        raise ErrorProduccion("Solo se inicia una orden planeada.")
    ajustes = {int(k): Decimal(v) for k, v in (ajustes or {}).items()}
    componentes = {c.id: c for c in orden.componentes.select_related("producto__producto")}
    for cid, cantidad in ajustes.items():
        if cid not in componentes:
            raise ErrorProduccion(f"El componente {cid} no es de esta orden.")
        if cantidad < 0:
            raise ErrorProduccion("La cantidad usada no puede ser negativa.")
        componentes[cid].cantidad = cantidad
    for producto, cantidad in adicionales:
        if producto.empresa_id != orden.empresa_id:
            raise ErrorProduccion("Los productos adicionales deben ser de la misma empresa.")
        c = ComponenteOrden.objects.create(orden=orden, producto=producto, cantidad_estandar=0, cantidad=Decimal(cantidad))
        componentes[c.id] = c
    r, creditos, total, estandar = Resultado(orden), [], CERO, CERO
    for comp in componentes.values():
        comp.producto.refresh_from_db(fields=["costo_promedio"])
        comp.costo_estandar = _r(comp.cantidad_estandar * comp.producto.costo_promedio)
        estandar += comp.costo_estandar
        nombre = comp.producto.producto.nombre
        if comp.cantidad_estandar == 0:
            r.avisos.append(f"{nombre} no está en la receta estándar: se usaron {_n(comp.cantidad)}.")
        elif abs(comp.desviacion_pct) > TOLERANCIA_DESVIACION:
            r.avisos.append(f"{nombre}: se usaron {_n(comp.cantidad)} contra {_n(comp.cantidad_estandar)} de la receta "
                            f"({'+' if comp.desviacion_pct > 0 else ''}{_n(comp.desviacion_pct)} %).")
        if comp.cantidad == 0:
            comp.costo = CERO
            comp.save(update_fields=["cantidad", "costo", "costo_estandar"])
            continue
        m = salida(comp.producto, comp.cantidad, MovimientoInventario.Origen.CONSUMO_PRODUCCION, orden.bodega, orden.numero)
        comp.costo = m.costo_total
        comp.save(update_fields=["cantidad", "costo", "costo_estandar"])
        creditos.append((cuenta_de(comp.producto), f"Consumo {comp.producto.producto.nombre}", m.costo_total))
        total += m.costo_total
        if existencia(comp.producto) < 0:
            r.avisos.append(f"{comp.producto.producto.nombre} quedó con existencia negativa: revise compras o conteo.")
    _asiento(orden, "inicio", [(cuenta_proceso(orden.empresa), "Inventario en proceso", total)], creditos, r.avisos)
    orden.costo_total, orden.costo_estandar = total, estandar
    orden.estado, orden.iniciada = OrdenProduccion.Estado.EN_PROCESO, timezone.now()
    orden.save(update_fields=["costo_total", "costo_estandar", "estado", "iniciada"])
    return r


@transaction.atomic
def terminar(orden: OrdenProduccion, cantidad_real=None):
    """Pasa el inventario en proceso a producto terminado con la cantidad realmente obtenida."""
    if orden.estado != OrdenProduccion.Estado.EN_PROCESO:
        raise ErrorProduccion("Solo se termina una orden en proceso.")
    cantidad = Decimal(cantidad_real) if cantidad_real is not None else orden.cantidad_planeada
    if cantidad <= 0:
        raise ErrorProduccion("La cantidad obtenida debe ser mayor que cero.")
    r = Resultado(orden)
    unitario = orden.costo_total / cantidad
    entrada(orden.producto_resultado, cantidad, unitario, MovimientoInventario.Origen.ENTRADA_PRODUCCION, orden.bodega,
            orden.numero)
    nombre = orden.producto_resultado.producto.nombre
    _asiento(orden, "terminación", [(cuenta_de(orden.producto_resultado), f"Entrada {nombre}", orden.costo_total)],
             [(cuenta_proceso(orden.empresa), "Inventario en proceso", orden.costo_total)], r.avisos)
    orden.cantidad_real, orden.costo_unitario = cantidad, unitario.quantize(Decimal("0.0001"))
    orden.estado, orden.terminada = OrdenProduccion.Estado.TERMINADA, timezone.now()
    orden.save(update_fields=["cantidad_real", "costo_unitario", "estado", "terminada"])
    if orden.merma_pct and orden.merma_pct > 0:
        unitario_txt = f"{orden.costo_unitario:,.2f}".replace(",", "#").replace(".", ",").replace("#", ".")
        merma_txt = str(orden.merma_pct).replace(".", ",")
        r.avisos.append(f"Merma de {merma_txt} %: el costo unitario sube a ${unitario_txt}.")
    return r


ENSAMBLABLES = ("PT", "PP", "RV")  # terminado, subreceta / en proceso, mercancía para la venta


@transaction.atomic
def ensamblar(resultado: ProductoEmpresa, cantidad, componentes, usuario=None, bodega=None, notas=""):
    """
    Ensamble en un paso: arma un producto terminado, una mercancía para la venta o una subreceta (en proceso, 1410)
    con productos que ya están en inventario. componentes = [(ProductoEmpresa, cantidad por unidad ensamblada)]
    """
    if resultado.clase not in ENSAMBLABLES:
        raise ErrorProduccion("El resultado de un ensamble debe ser producto terminado, subreceta (en proceso) o mercancía para la venta.")
    if not componentes:
        raise ErrorProduccion("Indique los componentes del ensamble.")
    cantidad = Decimal(cantidad)
    orden = OrdenProduccion.objects.create(
        empresa=resultado.empresa, numero=_numero(resultado.empresa, "EN"), tipo=OrdenProduccion.Tipo.ENSAMBLE,
        producto_resultado=resultado, bodega=bodega, cantidad_planeada=cantidad, creada_por=usuario, notas=notas,
        estado=OrdenProduccion.Estado.EN_PROCESO, iniciada=timezone.now())
    r, creditos, total = Resultado(orden), [], CERO
    for producto, por_unidad in componentes:
        if producto.empresa_id != resultado.empresa_id:
            raise ErrorProduccion("Los componentes deben ser de la misma empresa.")
        c = Decimal(por_unidad) * cantidad
        m = salida(producto, c, MovimientoInventario.Origen.ENSAMBLE, bodega, orden.numero)
        ComponenteOrden.objects.create(orden=orden, producto=producto, cantidad_estandar=c, cantidad=c, costo=m.costo_total,
                                       costo_estandar=m.costo_total)
        creditos.append((cuenta_de(producto), f"Componente {producto.producto.nombre}", m.costo_total))
        total += m.costo_total
    entrada(resultado, cantidad, total / cantidad, MovimientoInventario.Origen.ENSAMBLE, bodega, orden.numero)
    _asiento(orden, "ensamble", [(cuenta_de(resultado), f"Ensamble {resultado.producto.nombre}", total)], creditos, r.avisos)
    orden.costo_total, orden.costo_estandar, orden.cantidad_real = total, total, cantidad
    orden.costo_unitario = (total / cantidad).quantize(Decimal("0.0001"))
    orden.estado, orden.terminada = OrdenProduccion.Estado.TERMINADA, timezone.now()
    orden.save()
    return r


def anular(orden: OrdenProduccion):
    if orden.estado != OrdenProduccion.Estado.PLANEADA:
        raise ErrorProduccion("Solo se anula una orden que no ha empezado; una en proceso se termina con la cantidad real.")
    orden.estado = OrdenProduccion.Estado.ANULADA
    orden.save(update_fields=["estado"])
    return orden
