"""
Tableros por rol: cada persona abre Kaizen y ve con qué decide.

- Gerente: ventas, utilidad, caja disponible y proyección a 30 días, prime cost y las alertas más importantes.
- Restaurantero: ventas, comensales, food cost real frente a teórico, mejores y peores platos, alzas de compra, mermas, cocina.
- Cajero / administrador de punto: turnos y cuentas abiertas, diferencias de los últimos cierres.
- Contador: todas sus empresas en una tabla (cierre del mes, facturas por causar, obligaciones, pendientes).

Los semáforos comparan contra metas; mientras la empresa no fije las suyas se usan las de referencia de abajo.
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from . import modulos as M

CERO = Decimal("0")
METAS = {"food_cost": Decimal("32"), "prime_cost": Decimal("62"), "diferencia_costo": Decimal("2"), "costo_laboral": Decimal("30")}


def _semaforo(valor, meta, tolerancia=Decimal("3")):
    """verde si está en la meta o mejor; amarillo hasta la tolerancia; rojo si la pasa (menor es mejor)."""
    if valor is None:
        return "gris"
    valor = Decimal(valor)
    return "verde" if valor <= meta else "amarillo" if valor <= meta + tolerancia else "rojo"


def _anterior(desde, hasta):
    dias = (hasta - desde).days + 1
    return desde - timedelta(days=dias), desde - timedelta(days=1)


def _cambio(actual, anterior):
    return (Decimal(actual - anterior) * 100 / Decimal(anterior)).quantize(Decimal("0.1")) if anterior else None


def flujo_30_dias(empresa, hoy):
    """Disponible hoy + cobros de cartera que vencen en 30 días − pagos a proveedores y pagos programados en 30 días."""
    from contabilidad import servicios as S

    try:
        from contabilidad.models import PagoProgramado
    except ImportError:  # antes de los pagos programados (#78)
        PagoProgramado = None

    hasta = hoy + timedelta(days=30)

    def por_vencer(tipo):
        try:
            r = S.cartera(empresa, tipo, hoy)
        except Exception:  # noqa: BLE001 - sin contabilidad en Kaizen
            return CERO
        return sum((d["saldo"] for t in r["terceros"] for d in t["documentos"] if d["saldo"] > 0 and d["vence"] <= hasta), CERO)

    disponible = S.balance_prueba(empresa, hoy.replace(month=1, day=1), hoy, nivel=2)[0]
    caja = next((f["saldo_final"] for f in disponible if f["codigo"] == "11"), CERO)
    cobros, pagos = por_vencer("CXC"), por_vencer("CXP")
    programados = (PagoProgramado.objects.filter(empresa=empresa, activo=True, proximo__lte=hasta).aggregate(v=Sum("valor"))["v"]
                   if PagoProgramado else None) or CERO
    return {"disponible": caja, "cobros": cobros, "pagos_proveedores": pagos, "pagos_programados": programados,
            "proyectado": caja + cobros - pagos - programados}


def gerente(empresa, desde, hasta):
    from .tablero import tablero

    hoy = timezone.localdate()
    activos = M.activos(empresa)
    base = tablero(empresa)
    d = {"rol": "gerente", "desde": desde, "hasta": hasta, "empresa": empresa.razon_social, "modulos": sorted(activos),
         "contable": base.get("contable"), "pos": base.get("pos"), "metas": METAS}
    if M.CONTABILIDAD in activos and empresa.programa_contable == "KAI":
        d["flujo"] = flujo_30_dias(empresa, hoy)
    if M.POS in activos and M.COSTOS in activos:
        from inventario.informes_restaurante import resumen

        r = resumen(empresa, desde, hasta)
        d["restaurante"] = {k: r[k] for k in ("ventas_netas", "comensales", "ticket_comensal", "food_cost_real", "prime_cost_pct",
                                              "punto_equilibrio")}
        d["restaurante"]["semaforo_prime"] = _semaforo(r["prime_cost_pct"], METAS["prime_cost"])
        d["restaurante"]["semaforo_food"] = _semaforo(r["food_cost_real"], METAS["food_cost"])
    orden = {"alta": 0, "media": 1}
    d["alertas"] = sorted(base["recordatorios"], key=lambda x: (orden.get(x["nivel"], 2), -x["n"]))[:3]
    return d


def restaurantero(empresa, desde, hasta, punto=None):
    from inventario import informes_restaurante as IR

    r = IR.resumen(empresa, desde, hasta, punto)
    a_desde, a_hasta = _anterior(desde, hasta)
    ant = IR.resumen(empresa, a_desde, a_hasta, punto)
    menu = IR.ingenieria_menu(empresa, desde, hasta, punto)
    con_margen = [p for p in menu["platos"] if p["margen_total"] is not None]
    compras = IR.precios_compra(empresa, desde, hasta)
    inv = IR.rotacion(empresa, desde, hasta)
    tiempo = IR.ventas_tiempo(empresa, desde, hasta, punto)
    return {
        "rol": "restaurantero", "desde": desde, "hasta": hasta, "periodo_anterior": [a_desde, a_hasta], "metas": METAS,
        "kpis": [
            {"clave": "ventas", "nombre": "Ventas netas", "valor": r["ventas_netas"], "anterior": ant["ventas_netas"],
             "cambio": _cambio(r["ventas_netas"], ant["ventas_netas"]), "formato": "pesos"},
            {"clave": "comensales", "nombre": "Comensales", "valor": r["comensales"], "anterior": ant["comensales"],
             "cambio": _cambio(r["comensales"], ant["comensales"]), "formato": "numero"},
            {"clave": "ticket", "nombre": "Ticket por comensal", "valor": r["ticket_comensal"], "anterior": ant["ticket_comensal"],
             "cambio": _cambio(r["ticket_comensal"], ant["ticket_comensal"]), "formato": "pesos"},
            {"clave": "food_real", "nombre": "Food cost real", "valor": r["food_cost_real"], "formato": "pct",
             "semaforo": _semaforo(r["food_cost_real"], METAS["food_cost"]), "meta": METAS["food_cost"]},
            {"clave": "food_teorico", "nombre": "Food cost teórico", "valor": r["food_cost_teorico"], "formato": "pct"},
            {"clave": "diferencia", "nombre": "Real − teórico", "valor": r["diferencia_pct"], "formato": "pct",
             "semaforo": _semaforo(r["diferencia_pct"], METAS["diferencia_costo"], Decimal("1")), "meta": METAS["diferencia_costo"]},
            {"clave": "prime", "nombre": "Prime cost", "valor": r["prime_cost_pct"], "formato": "pct",
             "semaforo": _semaforo(r["prime_cost_pct"], METAS["prime_cost"]), "meta": METAS["prime_cost"]},
            {"clave": "mermas", "nombre": "Mermas", "valor": inv["mermas_total"], "formato": "pesos"},
        ],
        "mejores": sorted(con_margen, key=lambda p: -p["margen_total"])[:5],
        "peores": sorted(con_margen, key=lambda p: p["margen_total"])[:5],
        "alzas": [p for p in compras["productos"] if p["alerta"]][:5],
        "mermas": sorted((p for p in inv["productos"] if p["mermas"] > 0), key=lambda p: -p["mermas"])[:5],
        "por_hora": tiempo["por_hora"], "por_canal": tiempo["por_canal"], "cocina": tiempo["cocina"], "avisos": r["avisos"],
    }


def cajero(empresa, punto=None):
    from pos.models import Turno, Venta

    turnos = Turno.objects.filter(punto_venta__empresa=empresa).select_related("punto_venta", "cajero")
    ventas = Venta.objects.filter(punto_venta__empresa=empresa)
    if punto:
        turnos, ventas = turnos.filter(punto_venta=punto), ventas.filter(punto_venta=punto)
    abiertos = []
    for t in turnos.filter(estado="ABI"):
        v = t.ventas.filter(estado__in=["CER", "ENV"]).aggregate(total=Sum("total"), n=Sum("personas"))
        abiertos.append({"punto": t.punto_venta.nombre, "cajero": t.cajero.get_full_name() or t.cajero.username, "abierto": t.abierto,
                         "base": t.base_inicial, "ventas": v["total"] or CERO, "comensales": v["n"] or 0})
    cierres = [{"punto": t.punto_venta.nombre, "cajero": t.cajero.get_full_name() or t.cajero.username, "cerrado": t.cerrado,
                "esperado": t.efectivo_esperado, "contado": t.efectivo_contado, "diferencia": t.diferencia, "estado": t.get_estado_display()}
               for t in turnos.exclude(estado="ABI").order_by("-cerrado")[:10]]
    cuentas = [{"mesa": v.mesa, "punto": v.punto_venta.nombre, "creada": v.creada, "personas": v.personas, "total": v.total}
               for v in ventas.filter(estado="ABI").select_related("punto_venta").order_by("creada")[:30]]
    return {"rol": "cajero", "turnos_abiertos": abiertos, "cuentas_abiertas": cuentas, "ultimos_cierres": cierres,
            "diferencias_10": sum((c["diferencia"] or CERO for c in cierres), CERO)}


def contador(usuario):
    """Una fila por empresa visible: cierre del mes anterior, facturas por causar, obligaciones, pendientes contables."""
    from contabilidad.models import Pendiente, Periodo
    from documentos.models import Documento
    from tareas.models import Tarea

    from .models import empresas_de

    hoy = timezone.localdate()
    anterior = hoy.replace(day=1) - timedelta(days=1)
    filas = []
    for e in empresas_de(usuario).filter(es_plantilla=False).order_by("razon_social")[:300]:
        tareas = Tarea.objects.filter(empresa=e).exclude(estado__in=Tarea.CIERRAN)
        lleva = e.programa_contable == "KAI"
        cerrado = Periodo.objects.filter(empresa=e, anio=anterior.year, mes=anterior.month, cerrado=True).exists() if lleva else None
        fila = {"id": e.id, "empresa": e.razon_social, "nit": e.nit, "programa": e.get_programa_contable_display(),
                "mes_anterior_cerrado": cerrado,
                "por_causar": Documento.objects.filter(empresa=e, estado__in=["IMP", "PRO", "REV", "PEN"]).count(),
                "pendientes_contables": Pendiente.objects.filter(empresa=e).count() if lleva else 0,
                "vencidas": tareas.filter(fecha_limite__lt=hoy).count(),
                "esta_semana": tareas.filter(fecha_limite__range=(hoy, hoy + timedelta(days=7))).count()}
        fila["estado"] = ("rojo" if fila["vencidas"] or fila["pendientes_contables"] else
                          "amarillo" if fila["esta_semana"] or fila["por_causar"] or cerrado is False else "verde")
        filas.append(fila)
    filas.sort(key=lambda f: ({"rojo": 0, "amarillo": 1, "verde": 2}[f["estado"]], f["empresa"]))
    return {"rol": "contador", "hoy": hoy, "mes_anterior": f"{anterior:%m/%Y}", "empresas": filas,
            "totales": {k: sum(f[k] for f in filas) for k in ("por_causar", "pendientes_contables", "vencidas", "esta_semana")},
            "en_rojo": sum(1 for f in filas if f["estado"] == "rojo")}
