from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from empresas import modulos as M
from empresas.models import Organizacion

from .models import Cobro, ConfiguracionCobro, PrecioModulo


def precios():
    existentes = {p.modulo: p for p in PrecioModulo.objects.all()}
    return [{"modulo": m.codigo, "nombre": m.nombre, "valor_mensual": existentes[m.codigo].valor_mensual if m.codigo in existentes else Decimal(0)}
            for m in M.CATALOGO]


def detalle(org, fecha):
    tabla = {p["modulo"]: p for p in precios()}
    lineas = []
    for e in org.empresas.filter(es_plantilla=False).order_by("razon_social"):
        for codigo in sorted(M.activos(e, fecha)):
            p = tabla.get(codigo)
            if p and p["valor_mensual"] > 0:
                lineas.append({"empresa": e.razon_social, "modulo": codigo, "nombre": p["nombre"], "valor": str(p["valor_mensual"])})
    return lineas


def _ajuste(periodo, base):
    """Pesos de diferencia (1 a 999) para que ningún cobro abierto tenga el mismo valor que otro."""
    usados = set(Cobro.objects.filter(estado__in=[Cobro.Estado.PENDIENTE, Cobro.Estado.REPORTADO])
                 .values_list("valor_total", flat=True))
    for n in range(1, 1000):
        if base + n not in usados:
            return n
    raise ValueError("No hay un valor único disponible.")


@transaction.atomic
def generar(periodo=None, hoy=None):
    """Crea los cobros del mes de las organizaciones activas que tienen módulos con precio. No duplica."""
    hoy = hoy or timezone.localdate()
    periodo = (periodo or hoy).replace(day=1)
    conf = ConfiguracionCobro.actual()
    exentas = set(conf.exentas.values_list("id", flat=True))
    creados = []
    for org in Organizacion.objects.filter(activa=True).exclude(id__in=exentas):
        if Cobro.objects.filter(organizacion=org, periodo=periodo).exclude(estado=Cobro.Estado.ANULADO).exists():
            continue
        fin = (periodo + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        lineas = detalle(org, max(periodo, min(hoy, fin)))  # módulos activos en el mes (los que se activan a mitad de mes cuentan)
        base = sum((Decimal(l["valor"]) for l in lineas), Decimal(0))
        if base <= 0:
            continue
        ajuste = _ajuste(periodo, base)
        creados.append(Cobro.objects.create(organizacion=org, periodo=periodo, detalle=lineas, valor_base=base, ajuste=ajuste,
                                            valor_total=base + ajuste, vence=periodo + timedelta(days=conf.dia_corte + conf.dias_plazo - 1)))
    return creados


def generar_si_toca(hoy=None):
    """Se llama al abrir las pantallas de cobro: desde el día de corte, el cobro del mes ya existe (sin depender de un cron)."""
    hoy = hoy or timezone.localdate()
    if hoy.day >= ConfiguracionCobro.actual().dia_corte:
        return generar(hoy, hoy)
    return []


def conciliar(extracto):
    """Tras cargar el extracto de la cuenta de Kaizen BG: los abonos que coinciden con un cobro abierto lo dejan pagado."""
    conf = ConfiguracionCobro.actual()
    if not conf.cuenta_bancos_id or extracto.cuenta_id != conf.cuenta_bancos_id:
        return 0
    n = 0
    for linea in extracto.lineas.filter(valor__gt=0, cobro__isnull=True):
        c = Cobro.objects.filter(estado__in=[Cobro.Estado.PENDIENTE, Cobro.Estado.REPORTADO], valor_total=linea.valor,
                                 periodo__lte=linea.fecha).order_by("periodo").first()
        if c:
            c.estado, c.pagado_en, c.linea_extracto = Cobro.Estado.PAGADO, linea.fecha, linea
            c.nota = f"Pago identificado en el extracto: {linea.descripcion}"[:300]
            c.save()
            n += 1
    return n


def vencidos(org, hoy=None):
    hoy = hoy or timezone.localdate()
    return Cobro.objects.filter(organizacion=org, estado__in=[Cobro.Estado.PENDIENTE, Cobro.Estado.REPORTADO], vence__lt=hoy)


def periodo_desde_texto(t):
    try:
        a, m = str(t)[:7].split("-")
        return date(int(a), int(m), 1)
    except ValueError:
        return None
