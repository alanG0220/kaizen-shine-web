"""
Puente entre los módulos y el libro: cada módulo sigue armando su asiento como antes y, si la empresa
lleva la contabilidad en Kaizen, se registra aquí. Si no se puede (falta una cuenta, mes cerrado…),
queda como pendiente sin frenar la venta, la nómina o la producción; se reintenta cuando se corrija.
"""
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import Clase, Pendiente
from .servicios import ErrorContable, Linea, contabilizar, lleva_contabilidad


@dataclass
class Asiento:
    empresa: object
    fecha: object
    clase: str
    descripcion: str
    lineas: list
    error: str = ""  # lo que falta para poder contabilizarlo (queda pendiente con este mensaje)


def _venta(pk):
    from pos.models import Venta

    v = Venta.objects.select_related("punto_venta__empresa").get(pk=pk)
    lineas = [Linea(cuenta=m.cuenta, debito=m.debito, credito=m.credito, descripcion=m.descripcion, tercero=m.tercero,
                    centro_costo=getattr(v.punto_venta, "sede", None), documento=str(v.numero or v.pk))
              for m in v.asiento.select_related("cuenta", "tercero")]
    fecha = timezone.localdate(v.cerrada) if v.cerrada else timezone.localdate()
    return Asiento(v.punto_venta.empresa, fecha, Clase.POS, f"Venta {v.numero or v.pk} · {v.punto_venta.nombre}", lineas)


def _periodo_nomina(pk):
    from nomina.models import Periodo as PeriodoNomina

    from nomina.documentos import tercero_de

    p = PeriodoNomina.objects.select_related("empresa").get(pk=pk)
    terceros = {}

    def tercero(m):  # el empleado como tercero en sus líneas (salarios por pagar, prestaciones): cartera y exógena
        if m.empleado_id is None:
            return None
        if m.empleado_id not in terceros:
            terceros[m.empleado_id] = tercero_de(m.empleado)
        return terceros[m.empleado_id]

    lineas = [Linea(cuenta=m.cuenta, debito=m.debito, credito=m.credito, descripcion=m.descripcion, tercero=tercero(m))
              for m in p.movimientos.select_related("cuenta", "empleado")]
    return Asiento(p.empresa, p.hasta, Clase.NOMINA, str(p), lineas)


def _produccion(clave):
    from inventario.models import OrdenProduccion

    from inventario.produccion import completar_cuentas

    pk, etapa = clave.split("|", 1)
    o = OrdenProduccion.objects.select_related("empresa", "producto_resultado__producto").get(pk=pk)
    if o.asiento.filter(etapa=etapa, cuenta__isnull=True).exists():
        completar_cuentas(o)
    cuando = o.iniciada if etapa == "inicio" and o.iniciada else o.terminada or o.iniciada
    lineas = [Linea(cuenta=m.cuenta, debito=m.debito, credito=m.credito, descripcion=m.descripcion)
              for m in o.asiento.filter(etapa=etapa).select_related("cuenta")]
    return Asiento(o.empresa, timezone.localtime(cuando).date() if cuando else timezone.localdate(), Clase.PRODUCCION,
                   f"Orden {o.numero} · {etapa}", lineas)


def _toma_fisica(pk):
    from inventario.models import TomaFisica
    from inventario.toma_fisica import asiento

    t = TomaFisica.objects.select_related("empresa", "cuenta_faltante", "cuenta_sobrante").get(pk=pk)
    filas = asiento(t)
    falta = [desc for cuenta, desc, *_ in filas if cuenta is None]
    lineas = [Linea(cuenta=c, debito=d, credito=cr, descripcion=desc[:200], documento=t.numero) for c, desc, d, cr in filas if c]
    error = ("Falta la cuenta para: " + "; ".join(falta) + ".") if falta else ""
    fecha = timezone.localdate(t.aplicada) if t.aplicada else timezone.localdate()
    return Asiento(t.empresa, fecha, Clase.PRODUCCION, f"Toma física {t.numero} · {t.alcance}", lineas, error)


def _causacion(pk):
    from documentos.models import Causacion

    c = Causacion.objects.select_related("documento__empresa", "documento__tercero", "documento__sede").get(pk=pk)
    d = c.documento
    documento = f"{d.prefijo}{d.numero}"[:40]
    lineas = [Linea(cuenta=m.cuenta, debito=m.debito, credito=m.credito, descripcion=m.descripcion,
                    tercero=m.tercero or d.tercero, centro_costo=d.sede, documento=documento, vence=d.vencimiento)
              for m in c.movimientos.select_related("cuenta", "tercero")]
    nombre = d.tercero.nombre if d.tercero else ""
    return Asiento(d.empresa, d.fecha or timezone.localdate(), Clase.CAUSACION,
                   f"{d.get_tipo_display()} {d.prefijo}{d.numero} {nombre}".strip(), lineas)


def _documento_fe(pk):
    """Factura de venta, nota crédito o nota débito electrónica aceptada por la DIAN (las del POS van con la venta)."""
    from facturacion_electronica.contable import asiento_documento

    return asiento_documento(pk, Asiento)


CARGADORES = {"fe.documento": _documento_fe, "pos.venta": _venta, "nomina.periodo": _periodo_nomina, "inventario.orden": _produccion,
              "inventario.toma": _toma_fisica,
              "documentos.causacion": _causacion}


def cargar(origen):
    tipo, clave = origen.split(":", 1)
    return CARGADORES[tipo](clave)


def publicar(origen, usuario=None):
    """
    Registra en el libro lo que produjo un módulo. No lanza errores: si falla, queda pendiente.
    Devuelve el comprobante o None.
    """
    try:
        a = cargar(origen)
    except Exception:  # noqa: BLE001 — el documento de origen no existe o no se pudo leer
        return None
    if not lleva_contabilidad(a.empresa):
        return None
    try:
        if a.error:
            raise ErrorContable(a.error)
        with transaction.atomic():
            return contabilizar(a.empresa, a.fecha, a.clase, a.lineas, a.descripcion, origen=origen, usuario=usuario)
    except ErrorContable as e:
        if "ya está contabilizado" in str(e):
            return None
        p, creado = Pendiente.objects.get_or_create(empresa=a.empresa, origen=origen,
                                                    defaults={"descripcion": a.descripcion[:300], "error": str(e)})
        if not creado:
            p.error, p.intentos = str(e), p.intentos + 1
            p.save(update_fields=["error", "intentos"])
        return None


def reintentar(empresa, usuario=None):
    hechos = 0
    for p in list(Pendiente.objects.filter(empresa=empresa)):
        if publicar(p.origen, usuario) is not None:
            hechos += 1
    return hechos, Pendiente.objects.filter(empresa=empresa).count()


def cero_si_none(v):
    return v or Decimal("0")
