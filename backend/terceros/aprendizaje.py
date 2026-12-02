"""
Aprendizaje de la causación: cada aprobación o corrección enseña al sistema, para
que la próxima factura del mismo proveedor (o con los mismos productos) salga sola.

Cómo aprende:
1. Por proveedor (ReglaTercero): si el contador aprueba sin cambios, suma una
   aprobación seguida; si corrige, la regla toma la cuenta corregida y vuelve a empezar.
   Al llegar a N aprobaciones seguidas (por defecto 3, configurable por empresa) la regla
   queda APROBADA y AUTOMÁTICA.
2. Por ítem (ReglaItem): las líneas se reconocen contra el catálogo de productos
   por sus sinónimos ("CEB. CABEZONA" → Cebolla cabezona blanca) y se aprende qué
   cuenta lleva cada producto en esa empresa, venga del proveedor que venga.

Qué pasa la próxima vez (sugerir):
- Regla automática del proveedor → causación sin intervención. Según la empresa, queda
  aprobada directamente o lista para aprobar en lote con un clic.
- Regla del proveedor aún no automática → propuesta con su confianza.
- Proveedor nuevo pero productos conocidos → propuesta por ítem.
- Nada conocido → la IA propone (hito 4) y el contador decide; esa decisión también enseña.

Los impuestos y retenciones NUNCA se aprenden: se calculan con las tablas de tarifas.
"""
import unicodedata
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from inventario.models import ProductoEmpresa

from .models import ReglaItem, ReglaTercero


def _norm(texto):
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().upper()
    return " ".join(t.replace(".", " ").replace(",", " ").split())


def reconocer_producto(empresa, descripcion):
    """Producto activo de la empresa cuyo nombre o sinónimo aparece en la descripción (el más largo gana)."""
    desc = f" {_norm(descripcion)} "
    mejor, largo = None, 0
    for pe in ProductoEmpresa.objects.filter(empresa=empresa, activo=True).select_related("producto"):
        p = pe.producto
        for patron in [p.nombre, *p.sinonimos.splitlines()]:
            n = _norm(patron)
            if n and f" {n} " in desc and len(n) > largo:
                mejor, largo = p, len(n)
    return mejor


def _confianza(aprobadas, corregidas, seguidas, umbral):
    if aprobadas + corregidas == 0:
        return 0.0
    tasa = aprobadas / (aprobadas + corregidas)
    racha = min(seguidas / max(umbral, 1), 1.0)
    return round(0.5 * tasa + 0.5 * racha, 2)


@dataclass
class Sugerencia:
    cuenta_id: int | None = None
    origen: str = "ninguna"  # regla_automatica | regla | item | ninguna
    confianza: float = 0.0
    automatica: bool = False
    aprobar_directo: bool = False
    regla_id: int | None = None
    motivo: str = ""
    por_linea: list = field(default_factory=list)


def sugerir(empresa, tercero, descripciones=()):
    """Qué cuenta proponer para una factura, según lo aprendido."""
    umbral = empresa.aprendizaje_aprobaciones
    s = Sugerencia()
    regla = ReglaTercero.objects.filter(empresa=empresa, tercero=tercero, tipo_item="").first() if tercero else None
    for d in descripciones:
        prod = reconocer_producto(empresa, d)
        ri = ReglaItem.objects.filter(empresa=empresa, producto=prod).first() if prod else None
        s.por_linea.append({
            "descripcion": d, "producto": prod.nombre if prod else None,
            "cuenta_id": ri.cuenta_id if ri else None,
            "confianza": _confianza(ri.veces_aprobada, ri.veces_corregida, ri.aprobaciones_seguidas, umbral) if ri else 0.0,
        })
    if regla:
        s.cuenta_id, s.regla_id = regla.cuenta_id, regla.id
        s.confianza = _confianza(regla.veces_aprobada, regla.veces_corregida, regla.aprobaciones_seguidas, umbral)
        if regla.automatica and regla.estado == ReglaTercero.Estado.APROBADA:
            s.origen, s.automatica = "regla_automatica", True
            s.aprobar_directo = empresa.aprobacion_automatica
            s.motivo = f"Proveedor aprendido: {regla.aprobaciones_seguidas} aprobaciones seguidas sin corrección."
        else:
            s.origen = "regla"
            s.motivo = f"Regla del proveedor ({regla.veces_aprobada} aprobadas, {regla.veces_corregida} corregidas)."
        return s
    lineas_con_cuenta = [l for l in s.por_linea if l["cuenta_id"]]
    if lineas_con_cuenta:
        mejor = max(lineas_con_cuenta, key=lambda l: l["confianza"])
        s.cuenta_id, s.origen, s.confianza = mejor["cuenta_id"], "item", mejor["confianza"]
        s.motivo = f"Proveedor nuevo; productos conocidos ({', '.join(l['producto'] for l in lineas_con_cuenta)})."
    else:
        s.motivo = "Sin historial: requiere propuesta de la IA o del contador."
    return s


def _aprender(obj, cuenta, corregida, ahora):
    if corregida or obj.cuenta_id != cuenta.id:
        obj.cuenta = cuenta
        obj.veces_corregida += 1
        obj.aprobaciones_seguidas = 0 if corregida else 1
        if not corregida:
            obj.veces_aprobada += 1
    else:
        obj.veces_aprobada += 1
        obj.aprobaciones_seguidas += 1
    obj.ultima_vez = ahora


@transaction.atomic
def aprender(empresa, tercero, cuenta, usuario, descripciones=(), corregida=False, concepto_retencion=None):
    """
    Registrar la decisión del contador sobre una factura.
    `corregida=True` si cambió la cuenta que el sistema propuso; `cuenta` es la definitiva.
    """
    ahora = timezone.now()
    umbral = empresa.aprendizaje_aprobaciones
    regla, creada = ReglaTercero.objects.select_for_update().get_or_create(
        empresa=empresa, tercero=tercero, tipo_item="",
        defaults={"cuenta": cuenta, "estado": ReglaTercero.Estado.PROPUESTA},
    )
    if creada:
        regla.veces_aprobada, regla.aprobaciones_seguidas, regla.ultima_vez = 1, (0 if corregida else 1), ahora
        if corregida:
            regla.veces_corregida = 1
    else:
        _aprender(regla, cuenta, corregida, ahora)
    if concepto_retencion is not None:
        regla.concepto_retencion = concepto_retencion
    if corregida:
        regla.automatica = False  # una corrección le quita la automatización
    elif regla.aprobaciones_seguidas >= umbral and not regla.bloquear_automatica:
        regla.automatica = True
        regla.estado = ReglaTercero.Estado.APROBADA
        regla.aprobada_por = usuario
    regla.save()

    for d in descripciones:
        prod = reconocer_producto(empresa, d)
        if not prod:
            continue
        ri, creada = ReglaItem.objects.select_for_update().get_or_create(
            empresa=empresa, producto=prod, defaults={"cuenta": cuenta, "veces_aprobada": 1,
                                                      "aprobaciones_seguidas": 1, "ultima_vez": ahora},
        )
        if not creada:
            _aprender(ri, cuenta, corregida and ri.cuenta_id != cuenta.id, ahora)
            ri.save()
    return regla
