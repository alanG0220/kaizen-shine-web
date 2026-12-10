"""
Ventas con tarjeta y por plataformas (Rappi, DiDi…): quedan por cobrar en una auxiliar de la 1305 por cada forma
de cobro hasta que la franquicia o la plataforma consigna. El abono las cruza:

    Débito  banco ............................ valor neto consignado
    Débito  comisiones (530515) .............. comisión de la franquicia o plataforma
    Débito  IVA descontable (240810) ......... IVA de la comisión
    Débito  anticipos 135515 / 135517 / 135518  retención en la fuente, ReteIVA y ReteICA que practicó
    Crédito auxiliar 1305 de la forma de cobro  valor bruto liquidado

Así el saldo de cada auxiliar es lo que todavía no han pagado.
"""
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from empresas.models import CuentaPUC, FormaPago
from empresas.puc import ErrorPUC, crear_auxiliar

from . import servicios as S
from .activos import cuenta_de_movimiento
from .models import Clase, Movimiento

CERO = Decimal("0")
PADRE = "130505"
ESTANDAR = [("Tarjetas (datáfono)", "Ventas con tarjeta"), ("Rappi", "Ventas Rappi"), ("DiDi Food", "Ventas DiDi"),
            ("Otras plataformas", "Ventas otras plataformas")]
CUENTAS_ABONO = {"comision": "530515", "iva_comision": "240810", "retefuente": "135515", "reteiva": "135517",
                 "reteica": "135518"}


def formas_de_cobro(empresa):
    """Formas de pago cuya cuenta es una 1305 (tarjetas y plataformas), con lo que falta por cobrar."""
    formas = FormaPago.objects.filter(empresa=empresa, cuenta__codigo__startswith="1305").select_related("cuenta")
    saldos = {r["cuenta_id"]: (r["d"] or CERO) - (r["c"] or CERO)
              for r in Movimiento.objects.filter(comprobante__empresa=empresa, cuenta__in=[f.cuenta_id for f in formas])
              .values("cuenta_id").annotate(d=Sum("debito"), c=Sum("credito"))}
    return [{"id": f.id, "nombre": f.nombre, "cuenta_id": f.cuenta_id, "cuenta": f"{f.cuenta.codigo} {f.cuenta.nombre}",
             "por_cobrar": saldos.get(f.cuenta_id, CERO)} for f in formas]


@transaction.atomic
def preparar(empresa, nombres=None):
    """Crea las auxiliares de la 1305 y las formas de pago estándar que falten (no toca las que ya existen)."""
    hechos, errores = [], []
    for forma, cuenta in ESTANDAR:
        if nombres and forma not in nombres:
            continue
        if FormaPago.objects.filter(empresa=empresa, nombre=forma).exists():
            continue
        c = CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=PADRE, nombre__iexact=cuenta, movimiento=True).first()
        if c is None:
            try:
                c = crear_auxiliar(empresa, PADRE, cuenta)
            except ErrorPUC as e:
                errores.append(f"{forma}: {e}")
                continue
        FormaPago.objects.create(empresa=empresa, nombre=forma, cuenta=c, es_credito=False)
        hechos.append(f"{forma} → {c.codigo} {c.nombre}")
    return {"creadas": hechos, "errores": errores}


@dataclass
class Abono:
    forma: FormaPago
    fecha: object
    banco: CuentaPUC
    bruto: Decimal
    comision: Decimal = CERO
    iva_comision: Decimal = CERO
    retefuente: Decimal = CERO
    reteiva: Decimal = CERO
    reteica: Decimal = CERO
    referencia: str = ""
    tercero: object = None

    @property
    def neto(self):
        return self.bruto - self.comision - self.iva_comision - self.retefuente - self.reteiva - self.reteica


def registrar_abono(empresa, a: Abono, usuario=None):
    if a.forma.empresa_id != empresa.id or not (a.forma.cuenta and a.forma.cuenta.codigo.startswith("1305")):
        raise S.ErrorContable("La forma de cobro no es de esta empresa o no tiene una cuenta 1305.")
    if a.banco.empresa_id != empresa.id or not a.banco.codigo.startswith("11"):
        raise S.ErrorContable("El abono llega a una cuenta de caja o bancos (11).")
    valores = [a.bruto, a.comision, a.iva_comision, a.retefuente, a.reteiva, a.reteica]
    if a.bruto <= 0 or any(v < 0 for v in valores):
        raise S.ErrorContable("El valor liquidado debe ser mayor que cero y los descuentos no pueden ser negativos.")
    if a.neto <= 0:
        raise S.ErrorContable("Los descuentos no pueden ser iguales o mayores que el valor liquidado.")
    pendiente = next((f["por_cobrar"] for f in formas_de_cobro(empresa) if f["id"] == a.forma.id), CERO)
    if a.bruto > pendiente:
        raise S.ErrorContable(f"Se liquidan {a.bruto} pero en {a.forma.nombre} solo hay {pendiente} por cobrar.")
    desc = f"Abono {a.forma.nombre}" + (f" · {a.referencia}" if a.referencia else "")
    lineas = [S.Linea(cuenta=a.banco, debito=a.neto, descripcion=desc, tercero=a.tercero)]
    for campo, codigo in CUENTAS_ABONO.items():
        v = getattr(a, campo)
        if not v:
            continue
        cuenta = cuenta_de_movimiento(empresa, codigo)
        if cuenta is None:
            raise S.ErrorContable(f"Falta la cuenta {codigo} (o una auxiliar activa) en el plan de cuentas.")
        lineas.append(S.Linea(cuenta=cuenta, debito=v, descripcion=f"{desc} · {campo.replace('_', ' ')}", tercero=a.tercero))
    lineas.append(S.Linea(cuenta=a.forma.cuenta, credito=a.bruto, descripcion=desc, tercero=a.tercero))
    return S.contabilizar(empresa, a.fecha, Clase.ABONOS, lineas, desc, usuario=usuario)
