"""
PUC comercial común a todas las empresas (Decreto 2650 de 1993), hasta subcuenta (6 dígitos).

- Kaizen administra el catálogo base (CuentaPUCBase); ninguna empresa cambia códigos ni nombres de los
  niveles 1 a 6: así todas hablan el mismo idioma contable.
- Cada empresa tiene su copia y activa o desactiva cuentas según su negocio.
- Las auxiliares (8 dígitos) las crea la empresa debajo de una subcuenta (o de una cuenta sin subcuentas).
  En cuanto una subcuenta tiene auxiliares, el movimiento se registra en ellas.
"""
import csv
from decimal import Decimal
from pathlib import Path

from django.db import transaction
from django.db.models import Sum

ARCHIVO = Path(__file__).parent / "datos" / "puc_comercial_2650.csv"


class ErrorPUC(Exception):
    pass


def cargar_catalogo(modelo=None):
    """Crea o actualiza el catálogo base desde el CSV. Devuelve (creadas, actualizadas)."""
    if modelo is None:
        from .models import CuentaPUCBase as modelo
    existentes = {c.codigo: c for c in modelo.objects.all()}
    nuevas, cambiadas = [], []
    with open(ARCHIVO, encoding="utf-8") as f:
        for fila in csv.DictReader(f):
            activa = fila["activa"] == "1"
            c = existentes.get(fila["codigo"])
            if c is None:
                nuevas.append(modelo(codigo=fila["codigo"], nombre=fila["nombre"], activa_por_defecto=activa))
            elif (c.nombre, c.activa_por_defecto) != (fila["nombre"], activa):
                c.nombre, c.activa_por_defecto = fila["nombre"], activa
                cambiadas.append(c)
    modelo.objects.bulk_create(nuevas, batch_size=500)
    modelo.objects.bulk_update(cambiadas, ["nombre", "activa_por_defecto"], batch_size=500)
    return len(nuevas), len(cambiadas)


def _padre(codigo):
    if len(codigo) <= 1:
        return None
    return codigo[:1] if len(codigo) == 2 else codigo[:-2]


def tiene_movimientos(cuenta):
    from contabilidad.models import Movimiento

    return Movimiento.objects.filter(cuenta=cuenta).exists()


@transaction.atomic
def aplicar(empresa):
    """Completa el plan de la empresa con el PUC comercial y unifica los nombres de los niveles 1 a 6.

    No borra nada: las cuentas propias (auxiliares, o subcuentas que no están en el decreto) se conservan.
    Una cuenta acepta movimiento si no tiene hijas en el plan resultante.
    """
    from .models import CuentaPUC, CuentaPUCBase

    base = {c.codigo: c for c in CuentaPUCBase.objects.all()}
    if not base:
        raise ErrorPUC("El catálogo del PUC comercial no está cargado.")
    propias = {c.codigo: c for c in CuentaPUC.objects.filter(empresa=empresa)}
    nuevas, renombradas = [], 0
    for codigo, b in base.items():
        c = propias.get(codigo)
        if c is None:
            nuevas.append(CuentaPUC(empresa=empresa, codigo=codigo, nombre=b.nombre, activa=b.activa_por_defecto))
        elif c.nombre != b.nombre:
            c.nombre = b.nombre
            c.save(update_fields=["nombre"])
            renombradas += 1
    CuentaPUC.objects.bulk_create(nuevas, batch_size=500)
    from nomina.entidades import crear_auxiliares

    crear_auxiliares(empresa.pk, CuentaPUC)
    ajustar_movimiento(empresa)
    no_estandar = sorted(c for c in propias if len(c) <= 6 and c not in base)
    return {"creadas": len(nuevas), "renombradas": renombradas, "no_estandar": no_estandar,
            "total": CuentaPUC.objects.filter(empresa=empresa).count()}


def ajustar_movimiento(empresa):
    """Acepta movimiento la cuenta que no tiene hijas (activas o no)."""
    from .models import CuentaPUC

    cuentas = list(CuentaPUC.objects.filter(empresa=empresa).only("id", "codigo", "movimiento"))
    con_hijas = {_padre(c.codigo) for c in cuentas}
    # una auxiliar de 8 dígitos o más cuelga de su subcuenta aunque falten niveles intermedios
    con_hijas |= {c.codigo[:6] for c in cuentas if len(c.codigo) > 6}
    cambiar = [c for c in cuentas if c.movimiento != (c.codigo not in con_hijas)]
    for c in cambiar:
        c.movimiento = c.codigo not in con_hijas
    CuentaPUC.objects.bulk_update(cambiar, ["movimiento"], batch_size=500)
    return len(cambiar)


@transaction.atomic
def crear_auxiliar(empresa, padre_codigo, nombre, sufijo=None):
    """Auxiliar de 8 dígitos debajo de una subcuenta (o de una cuenta de 4 dígitos sin subcuentas)."""
    from nomina.entidades import protegida

    from .models import CuentaPUC

    if protegida(padre_codigo):
        raise ErrorPUC(f"Las auxiliares de {padre_codigo} (fondos y entidades de nómina) las crea Kaizen y no se modifican.")

    padre = CuentaPUC.objects.select_for_update().filter(empresa=empresa, codigo=padre_codigo).first()
    if padre is None:
        raise ErrorPUC(f"La cuenta {padre_codigo} no está en el plan de la empresa.")
    if len(padre.codigo) not in (4, 6):
        raise ErrorPUC("Las auxiliares se crean debajo de una subcuenta de 6 dígitos.")
    if len(padre.codigo) == 4 and CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=padre.codigo,
                                                           codigo__regex=r"^\d{6}$").exists():
        raise ErrorPUC(f"La cuenta {padre.codigo} tiene subcuentas: cree la auxiliar debajo de una de ellas.")
    if not padre.activa:
        raise ErrorPUC(f"La cuenta {padre.codigo} está inactiva. Actívela primero.")
    largo = len(padre.codigo) + 2
    hermanas = set(CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=padre.codigo)
                   .values_list("codigo", flat=True))
    if padre.movimiento and tiene_movimientos(padre) and not any(len(h) == largo for h in hermanas):
        raise ErrorPUC(f"La cuenta {padre.codigo} ya tiene movimientos. Para dividirla en auxiliares, traslade "
                       "primero su saldo con un comprobante.")
    if sufijo:
        if not (str(sufijo).isdigit() and len(str(sufijo)) == 2):
            raise ErrorPUC("El código de la auxiliar son 2 dígitos (01 a 99).")
        codigo = padre.codigo + str(sufijo)
        if codigo in hermanas:
            raise ErrorPUC(f"La auxiliar {codigo} ya existe.")
    else:
        libre = next((f"{n:02d}" for n in range(1, 100) if padre.codigo + f"{n:02d}" not in hermanas), None)
        if libre is None:
            raise ErrorPUC(f"La cuenta {padre.codigo} ya tiene 99 auxiliares.")
        codigo = padre.codigo + libre
    nombre = " ".join(str(nombre or "").split())
    if not nombre:
        raise ErrorPUC("Escriba el nombre de la auxiliar.")
    aux = CuentaPUC.objects.create(empresa=empresa, codigo=codigo, nombre=nombre[:200], movimiento=True, activa=True)
    if padre.movimiento:
        padre.movimiento = False
        padre.save(update_fields=["movimiento"])
    return aux


def saldo(cuenta_codigo, empresa):
    from contabilidad.models import Movimiento

    t = Movimiento.objects.filter(comprobante__empresa=empresa, cuenta__codigo__startswith=cuenta_codigo).aggregate(
        d=Sum("debito"), c=Sum("credito"))
    return (t["d"] or Decimal("0")) - (t["c"] or Decimal("0"))


@transaction.atomic
def activar(empresa, codigo, activa):
    """Activa o desactiva una cuenta. Desactivar alcanza a sus hijas; activar una hija activa sus padres.
    No se desactiva lo que tiene saldo ni lo que usa una retención o un concepto de la empresa."""
    from .models import CuentaPUC, Impuesto

    from nomina.entidades import SUBCUENTAS, protegida

    cuenta = CuentaPUC.objects.filter(empresa=empresa, codigo=codigo).first()
    if cuenta is None:
        raise ErrorPUC(f"La cuenta {codigo} no está en el plan de la empresa.")
    if not activa and (protegida(codigo) or any(s.startswith(codigo) for s in SUBCUENTAS)):
        raise ErrorPUC(f"La cuenta {codigo} lleva las auxiliares de fondos de nómina: la administra Kaizen y no se desactiva.")
    if activa:
        padres = [codigo[:n] for n in (1, 2, 4, 6) if n < len(codigo)]
        n = CuentaPUC.objects.filter(empresa=empresa, codigo__in=padres + [codigo], activa=False).update(activa=True)
        return n
    rama = CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=codigo, activa=True)
    if saldo(codigo, empresa):
        raise ErrorPUC(f"La cuenta {codigo} (o una de sus auxiliares) tiene saldo: déjela en cero antes de desactivarla.")
    usada = Impuesto.objects.filter(empresa=empresa, cuenta__in=rama).first()
    if usada:
        raise ErrorPUC(f"La cuenta {usada.cuenta.codigo} la usa «{usada.nombre}». Cambie esa parametrización primero.")
    return rama.update(activa=False)
