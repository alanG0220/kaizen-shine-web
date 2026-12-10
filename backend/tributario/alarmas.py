"""
Alarmas tributarias para el contador: lo que puede hacer que una factura, una retención o una declaración salga
con una tarifa equivocada.

- Tablas que rigen hoy y siguen en borrador (no se usan hasta validarlas).
- Tablas validadas que vencen pronto sin otra que las reemplace.
- Nuevas versiones en borrador que entran en vigencia pronto.
- Novedades normativas (reformas, decretos, fallos) que aún no se reflejan en las tablas.
- Sin tabla nacional vigente o sin tarifas de IVA e impoconsumo para facturar.
"""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from .models import NovedadNormativa, TablaTarifas

DIAS_AVISO = 45
ALTA, MEDIA, INFO = "alta", "media", "info"


def _nombre(t):
    donde = f" de {t.municipio.nombre}" if t.municipio_id else ""
    return f"«{t.nombre}»{donde}"


def alarmas(hoy=None):
    hoy = hoy or timezone.localdate()
    limite = hoy + timedelta(days=DIAS_AVISO)
    r = []
    vigentes = TablaTarifas.objects.filter(vigente_desde__lte=hoy).filter(Q(vigente_hasta__isnull=True) | Q(vigente_hasta__gte=hoy))
    for t in vigentes.filter(estado=TablaTarifas.Estado.BORRADOR).select_related("municipio"):
        if not vigentes.filter(alcance=t.alcance, municipio_id=t.municipio_id, estado=TablaTarifas.Estado.VALIDADA).exists():
            r.append({"nivel": ALTA, "titulo": f"La tabla {_nombre(t)} rige hoy y está en borrador",
                      "detalle": "Mientras no la valide un contador, no se usa: las retenciones y tarifas de esa vigencia no se calculan.",
                      "accion": "Revisarla y validarla en Administración → Tablas de tarifas."})
    nacional = vigentes.filter(alcance=TablaTarifas.Alcance.NACIONAL).order_by("-estado", "-vigente_desde").first()
    if nacional is None:
        r.append({"nivel": ALTA, "titulo": "No hay tabla nacional vigente",
                  "detalle": "Sin ella no hay UVT, retenciones ni tarifas de IVA e impoconsumo para facturar.",
                  "accion": "Crear la tabla nacional de este año."})
    elif not nacional.tarifas_impuesto.exists():
        r.append({"nivel": ALTA, "titulo": f"La tabla {_nombre(nacional)} no tiene tarifas de IVA ni impoconsumo",
                  "detalle": "La factura de venta no puede ofrecer tarifas.", "accion": "Agregar las tarifas a la tabla."})
    for t in TablaTarifas.objects.filter(estado=TablaTarifas.Estado.VALIDADA, vigente_hasta__gte=hoy,
                                         vigente_hasta__lte=limite).select_related("municipio"):
        siguiente = TablaTarifas.objects.filter(alcance=t.alcance, municipio_id=t.municipio_id,
                                                vigente_desde__gt=t.vigente_hasta).exists()
        if not siguiente:
            r.append({"nivel": MEDIA, "titulo": f"La tabla {_nombre(t)} vence el {t.vigente_hasta:%d/%m/%Y}",
                      "detalle": "No hay una versión siguiente creada.",
                      "accion": "Crear la nueva versión con la norma que la reemplaza."})
    for t in TablaTarifas.objects.filter(estado=TablaTarifas.Estado.BORRADOR, vigente_desde__gt=hoy,
                                         vigente_desde__lte=limite).select_related("municipio"):
        r.append({"nivel": MEDIA, "titulo": f"La tabla {_nombre(t)} entra en vigencia el {t.vigente_desde:%d/%m/%Y} y sigue en borrador",
                  "detalle": t.norma, "accion": "Validarla antes de esa fecha."})
    for n in NovedadNormativa.objects.filter(tablas_actualizadas=False).exclude(estado=NovedadNormativa.Estado.DESCARTADA):
        pronto = n.vigencia_desde and n.vigencia_desde <= limite
        nivel = ALTA if n.estado != NovedadNormativa.Estado.PROYECTO and pronto else MEDIA if pronto or n.estado != NovedadNormativa.Estado.PROYECTO else INFO
        cuando = f" · aplicaría desde {n.vigencia_desde:%d/%m/%Y}" if n.vigencia_desde else ""
        r.append({"nivel": nivel, "titulo": f"{n.titulo} ({n.get_estado_display().lower()}){cuando}",
                  "detalle": f"{n.norma}. Afecta: {n.impuestos}. {n.resumen}".strip(), "enlace": n.enlace, "novedad": n.id,
                  "accion": "Cuando sea ley, crear la nueva versión de las tablas y marcar la novedad como reflejada."})
    orden = {ALTA: 0, MEDIA: 1, INFO: 2}
    return sorted(r, key=lambda x: orden[x["nivel"]])


def tarifas_para_facturar(fecha):
    """Tarifas de IVA e impoconsumo de la tabla nacional que rige en la fecha (validada, o la de borrador con aviso)."""
    from .servicios import SinTablaVigente, tabla_vigente

    validada = True
    try:
        t = tabla_vigente(fecha)
    except SinTablaVigente:
        try:
            t, validada = tabla_vigente(fecha, solo_validadas=False), False
        except SinTablaVigente:
            return {"tabla": None, "validada": False, "iva": [], "inc": []}
    lista = lambda imp: [{"tarifa": x.tarifa, "nombre": x.nombre, "norma": x.norma}  # noqa: E731
                         for x in t.tarifas_impuesto.filter(impuesto=imp)]
    return {"tabla": t.nombre, "validada": validada, "iva": lista("IVA"), "inc": lista("INC")}
