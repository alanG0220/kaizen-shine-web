"""
Impuestos predeterminados y auditoría de la parametrización.

Mejora Kaizen sobre SIIGO (recorrido del 2 dic 2026): SIIGO deja crear tarifas
manuales y escoger cualquier cuenta, y en una empresa real se encontró un ReteICA
del 10 por mil contabilizado en la cuenta "Rete Ica 13.8" y un IVA 0 % en las
cuentas del 19 %. Aquí:

1. Las retenciones nacen de la tabla legal (`tributario`): tarifa, concepto y cuenta
   PUC predeterminados. No hay tarifas manuales.
2. Cada tarifa tiene su propia cuenta auxiliar, con el mismo nombre del impuesto.
   Una cuenta no se comparte entre tarifas distintas.
3. `auditar` revisa la parametrización existente (por ejemplo, la importada de SIIGO)
   y explica cada error encontrado y cómo corregirlo.
"""
import re
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction

from .models import CuentaPUC, Impuesto

NOMBRES_TIPO = {"RTF": "Retefuente", "RIV": "ReteIVA", "RIC": "ReteICA"}


# --------------------------------------------------------------------- tarifas legales
def tarifas_legales():
    """
    Todas las tarifas que existen en las tablas legales (borrador o validadas):
    {clave_legal: (cuenta_puc, nombre sugerido, porcentaje, concepto, municipio)}.
    """
    from tributario.models import ConceptoRetencion, TablaTarifas, TarifaICA
    from tributario.servicios import clave_legal

    legales = {}
    for c in ConceptoRetencion.objects.select_related("tabla"):
        for tarifa in {c.tarifa_declarante, c.tarifa_no_declarante}:
            clave = clave_legal("RTF", tarifa, concepto=c.codigo)
            legales[clave] = (c.cuenta_puc, f"Retefuente {c.nombre} {_num(tarifa)}%", Decimal(tarifa), c.codigo, "")
    for t in TablaTarifas.objects.filter(alcance="NAL").exclude(reteiva_porcentaje=None):
        clave = clave_legal("RIV", t.reteiva_porcentaje)
        legales[clave] = (t.cuenta_reteiva or "2367", f"ReteIVA {_num(t.reteiva_porcentaje)}%", t.reteiva_porcentaje, "", "")
    for t in TablaTarifas.objects.filter(alcance="MUN").select_related("municipio"):
        por_mil = {i.tarifa_por_mil for i in TarifaICA.objects.filter(tabla=t)}
        por_mil |= {x for x in (t.tarifa_residual_comercio, t.tarifa_residual_servicios) if x}
        for pm in por_mil:
            clave = clave_legal("RIC", pm, municipio=t.municipio.codigo_dane)
            legales[clave] = (t.cuenta_reteica or "2368", f"ReteICA {t.municipio.nombre} {_num(pm)} por mil",
                              Decimal(pm) / 10, "", t.municipio.codigo_dane)
    return legales


def _num(valor):
    """13.800 → '13,8'; 2.50 → '2,5'."""
    texto = f"{Decimal(valor).normalize():f}"
    return texto.replace(".", ",")


# --------------------------------------------------------------------- validación
def errores_impuesto(imp: Impuesto, legales=None):
    """Errores que impiden guardar una retención (se usa en clean() y en la auditoría)."""
    if imp.tipo not in Impuesto.RETENCIONES:
        return {}
    legales = tarifas_legales() if legales is None else legales
    errores = {}
    legal = legales.get(imp.clave_legal)
    if legal is None:
        errores["porcentaje"] = (
            "Tarifa manual: no existe en las tablas legales. En Kaizen las retenciones son predeterminadas; "
            "si cambió la norma, cree la nueva versión de la tabla de tarifas y el impuesto se genera desde ella."
        )
    else:
        cuenta_ley, _, porcentaje, _, _ = legal
        if Decimal(imp.porcentaje) != porcentaje:
            errores["porcentaje"] = f"La tarifa legal es {porcentaje}%; no se puede cambiar a mano."
        if imp.cuenta_id is None:
            errores["cuenta"] = f"Falta la cuenta: debe ser una auxiliar de la {cuenta_ley}."
        elif not imp.cuenta.codigo.startswith(cuenta_ley):
            errores["cuenta"] = f"La cuenta {imp.cuenta.codigo} no pertenece a la {cuenta_ley} que fija la norma."
    if imp.cuenta_id:
        otra = (Impuesto.objects.filter(empresa_id=imp.empresa_id, cuenta_id=imp.cuenta_id, tipo__in=Impuesto.RETENCIONES)
                .exclude(pk=imp.pk).exclude(clave_legal=imp.clave_legal).first())
        if otra:
            errores["cuenta"] = (f"La cuenta {imp.cuenta.codigo} ya es de «{otra.nombre}». "
                                 "Cada tarifa lleva su propia cuenta para que los saldos no se mezclen.")
    return errores


# --------------------------------------------------------------------- predeterminados
def _cuenta_auxiliar(empresa, prefijo, nombre):
    """Busca la auxiliar con ese nombre bajo el prefijo o la crea con el siguiente consecutivo."""
    existente = CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=prefijo, nombre__iexact=nombre).first()
    if existente:
        return existente
    raiz = prefijo if len(prefijo) >= 6 else prefijo + "05"  # 2367 → 236705
    usados = {c[len(raiz):] for c in CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=raiz)
              .values_list("codigo", flat=True) if len(c) == len(raiz) + 2}
    siguiente = next(f"{n:02d}" for n in range(1, 100) if f"{n:02d}" not in usados)
    aux = CuentaPUC.objects.create(empresa=empresa, codigo=raiz + siguiente, nombre=nombre, movimiento=True)
    CuentaPUC.objects.filter(empresa=empresa, codigo=raiz).update(movimiento=False, activa=True)  # el movimiento va en la auxiliar
    return aux


@transaction.atomic
def impuesto_para(empresa, clave, legales=None):
    """El impuesto predeterminado de esa tarifa legal en la empresa (lo crea con su cuenta si no existe)."""
    legales = tarifas_legales() if legales is None else legales
    imp = Impuesto.objects.filter(empresa=empresa, clave_legal=clave, activo=True).first()
    if imp:
        return imp
    if clave not in legales:
        raise ValueError(f"La tarifa {clave} no existe en las tablas legales.")
    cuenta_ley, nombre, porcentaje, concepto, municipio = legales[clave]
    return Impuesto.objects.create(
        empresa=empresa, tipo=clave.split(":")[0], nombre=nombre, porcentaje=porcentaje,
        cuenta=_cuenta_auxiliar(empresa, cuenta_ley, nombre), concepto=concepto, municipio=municipio,
        clave_legal=clave, predeterminado=True,
    )


def crear_predeterminados(empresa):
    """Genera las retenciones que la empresa puede practicar según su perfil tributario."""
    legales = tarifas_legales()
    municipios = {c.strip() for c in (empresa.municipios_ica or "").split(",") if c.strip()}
    creados = []
    for clave, (_, _, _, _, municipio) in sorted(legales.items()):
        tipo = clave.split(":")[0]
        if empresa.regimen_simple:
            continue
        if tipo == "RTF" and not empresa.agente_retencion:
            continue
        if tipo == "RIV" and not empresa.agente_retencion_iva:
            continue
        if tipo == "RIC" and municipio not in municipios:
            continue
        antes = Impuesto.objects.filter(empresa=empresa, clave_legal=clave).exists()
        imp = impuesto_para(empresa, clave, legales)
        if not antes:
            creados.append(imp)
    return creados


# --------------------------------------------------------------------- auditoría
@dataclass
class Hallazgo:
    impuesto: str
    problema: str
    correccion: str
    gravedad: str = "error"  # error | aviso


_NUMERO = re.compile(r"\d+(?:[.,]\d+)?")


def _numeros(texto):
    return {Decimal(n.replace(",", ".")) for n in _NUMERO.findall(texto or "")}


def _tarifas_equivalentes(imp):
    """La tarifa tal como podría aparecer en un nombre de cuenta: 1,38 % = 13,8 por mil."""
    p = Decimal(imp.porcentaje)
    return {p.normalize(), (p * 10).normalize()} if imp.tipo == "RIC" else {p.normalize()}


def auditar(empresa):
    """Revisa todos los impuestos de la empresa y devuelve los hallazgos con su corrección."""
    legales = tarifas_legales()
    hallazgos = []
    for imp in Impuesto.objects.filter(empresa=empresa, activo=True).select_related(
            "cuenta", "cuenta_ventas", "cuenta_devolucion_ventas", "cuenta_devolucion_compras"):
        etiqueta = f"{imp.get_tipo_display()} «{imp.nombre}»"
        # 1. Cuenta cuyo nombre anuncia otra tarifa (ej. ReteICA 10 ‰ en «Rete Ica 13.8», IVA 0 % en «IVA 19 %»).
        for campo in ("cuenta", "cuenta_ventas", "cuenta_devolucion_ventas", "cuenta_devolucion_compras"):
            cuenta = getattr(imp, campo)
            if cuenta is None or imp.por_valor:
                continue
            en_nombre = {n for n in _numeros(cuenta.nombre) if n < 100}  # descarta años y códigos
            if en_nombre and not (en_nombre & _tarifas_equivalentes(imp)):
                hallazgos.append(Hallazgo(
                    etiqueta,
                    f"La {campo.replace('_', ' ')} es {cuenta} y su nombre indica otra tarifa "
                    f"({', '.join(_num(n) for n in sorted(en_nombre))}) que la del impuesto ({_num(imp.porcentaje)}%).",
                    "Asigne la cuenta auxiliar de esta tarifa o regenere el impuesto predeterminado."))
        # 2. Retenciones: tarifa manual, cuenta fuera del PUC legal o compartida.
        if imp.tipo in Impuesto.RETENCIONES:
            if not imp.clave_legal:
                hallazgos.append(Hallazgo(
                    etiqueta, "Retención creada a mano, sin tarifa legal asociada.",
                    "Use «Crear retenciones predeterminadas»: Kaizen la crea desde la tabla vigente con su cuenta.",
                    "aviso"))
                continue
            for campo, texto in errores_impuesto(imp, legales).items():
                hallazgos.append(Hallazgo(etiqueta, texto, "Corrija la cuenta o la tarifa desde la tabla legal."))
    return hallazgos
