"""
Factura de compra manual (causación a mano), para lo que no llega por la DIAN o se causa sin XML.

Cada línea va por CUENTA (gasto, servicio, activo) o por INVENTARIO (producto: entra al kárdex al costo y se debita su
cuenta de inventario). Kaizen calcula el IVA descontable, las retenciones con la tabla vigente a la fecha y la cuenta
por pagar (crédito) o la salida de caja o banco (contado). Primero se ve el asiento; se registra al confirmar.
Si la empresa no tiene cuenta de IVA descontable para esa tarifa (no responsable de IVA), el IVA se suma al costo.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction

from empresas.models import CuentaPUC, FormaPago, Impuesto
from terceros.models import Tercero

from .models import Clase, Comprobante
from .servicios import ErrorContable, Linea, contabilizar

CERO = Decimal("0")


def _d(v, nombre):
    try:
        return Decimal(str(v if v not in (None, "") else 0).replace(",", "."))
    except InvalidOperation:
        raise ErrorContable(f"{nombre} no es un número válido.") from None


def _peso(v):
    return v.quantize(Decimal("1"), ROUND_HALF_UP)


@dataclass
class Compra:
    lineas: list = field(default_factory=list)  # [Linea]
    inventario: list = field(default_factory=list)  # [(producto, cantidad, costo_unitario, bodega)]
    avisos: list = field(default_factory=list)
    base: Decimal = CERO
    iva: Decimal = CERO
    retenciones: Decimal = CERO
    por_pagar: Decimal = CERO


def armar(empresa, datos) -> Compra:
    """Valida y arma el asiento sin registrar nada."""
    from documentos.causacion import _cuenta_iva
    from empresas.impuestos import impuesto_para
    from inventario.models import ProductoEmpresa
    from inventario.produccion import cuenta_de
    from tributario.models import Municipio
    from tributario.servicios import SinTablaVigente, calcular_retenciones

    tercero = Tercero.objects.filter(pk=datos.get("tercero")).first()
    if tercero is None:
        raise ErrorContable("Elija el proveedor.")
    numero = str(datos.get("numero") or "").strip().upper()
    if not numero:
        raise ErrorContable("Escriba el número de la factura del proveedor (prefijo y número).")
    try:
        fecha = date.fromisoformat(str(datos.get("fecha")))
    except ValueError:
        raise ErrorContable("Fecha no válida.") from None
    vence = date.fromisoformat(str(datos["vence"])) if datos.get("vence") else fecha
    doc = f"{numero}"
    c = Compra()
    gasto_por_cuenta = {}
    incluido = bool(datos.get("iva_incluido"))
    centro = None
    if datos.get("centro_costo"):
        from empresas.models import Sede

        centro = Sede.objects.filter(empresa=empresa, pk=datos["centro_costo"]).first()

    def neto(bruto, descuento, tarifa):
        """Valor antes de IVA: bruto − descuento; con IVA incluido se le saca el IVA."""
        v = bruto - descuento
        return _peso(v * 100 / (100 + tarifa)) if incluido and tarifa else _peso(v)

    for i, l in enumerate(datos.get("lineas") or [], start=1):
        tarifa = _d(l.get("iva"), f"El IVA de la línea {i}")
        descuento = _d(l.get("descuento"), f"El descuento de la línea {i}")
        if l.get("producto"):
            p = ProductoEmpresa.objects.filter(empresa=empresa, pk=l["producto"], activo=True).select_related("producto").first()
            if p is None:
                raise ErrorContable(f"Línea {i}: el producto no está activo en la empresa.")
            cantidad, unitario = _d(l.get("cantidad"), f"La cantidad de la línea {i}"), _d(l.get("costo"), f"El costo de la línea {i}")
            if cantidad <= 0 or unitario < 0:
                raise ErrorContable(f"Línea {i}: cantidad y costo deben ser positivos.")
            base, cuenta, texto = neto(cantidad * unitario, descuento, tarifa), cuenta_de(p), f"{p.producto.nombre} × {cantidad.normalize()}"
            if cuenta is None:
                raise ErrorContable(f"Línea {i}: el producto {p.producto.nombre} no tiene cuenta de inventario.")
            item = [p, cantidad, (base / cantidad).quantize(Decimal("0.0001")), None]
            c.inventario.append(item)
        else:
            cuenta = CuentaPUC.objects.filter(empresa=empresa, pk=l.get("cuenta"), movimiento=True, activa=True).first()
            if cuenta is None:
                raise ErrorContable(f"Línea {i}: elija una cuenta de movimiento (6 u 8 dígitos).")
            cantidad = _d(l.get("cantidad") or 1, f"La cantidad de la línea {i}")
            base = neto(cantidad * _d(l.get("valor"), f"El valor de la línea {i}"), descuento, tarifa)
            texto, item = str(l.get("descripcion") or cuenta.nombre), None
            if base <= 0:
                raise ErrorContable(f"Línea {i}: el valor debe ser mayor que cero.")
        iva = _peso(base * tarifa / 100)
        imp_iva = _cuenta_iva(empresa, tarifa) if iva else None
        if iva and (imp_iva is None or imp_iva.cuenta_id is None):  # no responsable: el IVA es mayor costo
            c.avisos.append(f"Línea {i}: sin cuenta de IVA descontable del {tarifa.normalize()} %; el IVA se suma al costo.")
            base_costo = base + iva
            if item:
                item[2] = (base_costo / item[1]).quantize(Decimal("0.0001"))
            iva_desc = CERO
        else:
            base_costo, iva_desc = base, iva
        gasto_por_cuenta.setdefault(cuenta.pk, [cuenta, texto, CERO])[2] += base_costo
        if iva_desc:
            c.lineas.append(Linea(cuenta=imp_iva.cuenta, debito=iva_desc, tercero=tercero, documento=doc,
                                  descripcion=f"IVA descontable {tarifa.normalize()} % · {numero}"))
        c.base += base
        c.iva += iva
    if not gasto_por_cuenta:
        raise ErrorContable("Agregue al menos una línea.")
    for cuenta, texto, valor in gasto_por_cuenta.values():
        c.lineas.insert(0, Linea(cuenta=cuenta, debito=valor, tercero=tercero, documento=doc, centro_costo=centro,
                                 descripcion=f"{texto} · Factura {numero}"[:300]))
    # Retenciones con la tabla vigente a la fecha de la factura
    if datos.get("retenciones", True):
        sede = empresa.sedes.first() if hasattr(empresa, "sedes") else None
        municipio = Municipio.objects.filter(codigo_dane=getattr(sede, "municipio", "")).first() if sede else None
        try:
            r = calcular_retenciones(empresa, tercero, fecha, c.base, c.iva, datos.get("concepto") or "COMPRAS_GENERALES", municipio)
            c.avisos.extend(r.avisos)
            for ret in r.retenciones:
                if ret.aplica and ret.valor:
                    imp = impuesto_para(empresa, ret.clave)
                    c.lineas.append(Linea(cuenta=imp.cuenta, credito=ret.valor, tercero=tercero, documento=doc,
                                          descripcion=f"{imp.nombre} · {numero}"))
                    c.retenciones += ret.valor
        except SinTablaVigente as e:
            c.avisos.append(f"No se calcularon retenciones: {e}")
        except ValueError as e:
            c.avisos.append(f"Retención sin tarifa legal: {e}")
    total_debito = sum((l.debito for l in c.lineas), CERO)
    c.por_pagar = total_debito - c.retenciones
    if datos.get("forma") == "contado":
        caja = CuentaPUC.objects.filter(empresa=empresa, pk=datos.get("cuenta_pago"), movimiento=True, activa=True).first()
        if caja is None or not caja.codigo.startswith("11"):
            raise ErrorContable("Compra de contado: elija la caja o el banco (cuenta 11) de donde salió el pago.")
        c.lineas.append(Linea(cuenta=caja, credito=c.por_pagar, tercero=tercero, documento=doc, descripcion=f"Pago factura {numero}"))
    else:
        fp = FormaPago.objects.filter(empresa=empresa, es_credito=True).select_related("cuenta")
        fp = fp.filter(por_defecto=True).first() or fp.first()
        cuenta = fp.cuenta if fp else CuentaPUC.objects.filter(empresa=empresa, codigo__regex=r"^2205\d{2,}$", movimiento=True,
                                                                  activa=True).order_by("codigo").first()
        if cuenta is None:
            raise ErrorContable("No hay cuenta de proveedores (2205): configúrela en la forma de pago a crédito.")
        c.lineas.append(Linea(cuenta=cuenta, credito=c.por_pagar, tercero=tercero, documento=doc, vence=vence,
                              descripcion=f"Factura de compra {numero}"))
    c.tercero, c.fecha, c.numero = tercero, fecha, numero
    return c


def origen(c: Compra):
    return f"compra:{c.tercero.nit}:{c.numero}"[:60]


@transaction.atomic
def registrar(empresa, datos, usuario=None):
    from inventario.models import MovimientoInventario
    from inventario.produccion import entrada

    c = armar(empresa, datos)
    if Comprobante.objects.filter(empresa=empresa, origen=origen(c), estado=Comprobante.Estado.CONTABILIZADO).exists():
        raise ErrorContable(f"La factura {c.numero} de {c.tercero.nombre} ya está registrada.")
    for p, cantidad, unitario, bodega in c.inventario:
        entrada(p, cantidad, unitario, MovimientoInventario.Origen.COMPRA, bodega, c.numero)
    return contabilizar(empresa, c.fecha, Clase.COMPRA, c.lineas, f"Factura de compra {c.numero} · {c.tercero.nombre}"[:300],
                        origen=origen(c), usuario=usuario)


def vista(c: Compra):
    return {"lineas": [{"cuenta": f"{l.cuenta.codigo} {l.cuenta.nombre}", "descripcion": l.descripcion, "debito": l.debito,
                        "credito": l.credito} for l in c.lineas],
            "base": c.base, "iva": c.iva, "retenciones": c.retenciones, "por_pagar": c.por_pagar, "avisos": c.avisos,
            "inventario": len(c.inventario)}
