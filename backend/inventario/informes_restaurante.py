"""
Informes de gestión para restaurantes: lo que el dueño mira cada semana para decidir.

Todo sale de lo que Kaizen ya registra, sin digitar nada aparte:
- POS: ventas cerradas, comensales (personas), canal, hora, comandas (tiempos de cocina).
- Descargue teórico por receta (ConsumoInventario) y kárdex (MovimientoInventario) para el costo real.
- Recetas y su costeo; compras al kárdex (último costo frente al anterior y al promedio).
- Nómina (devengado + aportes + provisiones) para el prime cost; contabilidad (gastos 51 y 52) para el punto de equilibrio.

Costo real del periodo = inventario inicial + compras − inventario final (incluye mermas, robos y porciones de más).
Costo teórico = lo que dicen las recetas de lo que se vendió. La diferencia es la pérdida que hay que explicar.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Case, F, Sum, When
from django.utils import timezone

CERO = Decimal("0")
DOS = Decimal("0.01")
CLASES_MENU = {("A", "A"): "Estrella", ("A", "B"): "Caballo de batalla", ("B", "A"): "Enigma", ("B", "B"): "Perro"}
CONSEJO_MENU = {"Estrella": "Mantener: calidad y lugar destacado en la carta.",
                "Caballo de batalla": "Se vende mucho pero deja poco: revisar receta o subir precio con cuidado.",
                "Enigma": "Deja buen margen pero se vende poco: promover, mejor foto y ubicación.",
                "Perro": "Poco margen y poca venta: rediseñar o sacar de la carta."}
DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]


def _pct(parte, total):
    return (Decimal(parte) * 100 / Decimal(total)).quantize(DOS) if total else None


def _rango(desde, hasta):
    tz = timezone.get_current_timezone()
    return (timezone.make_aware(datetime.combine(desde, time.min), tz),
            timezone.make_aware(datetime.combine(hasta + timedelta(days=1), time.min), tz))


def _ventas(empresa, desde, hasta, punto=None):
    from pos.models import Venta

    ini, fin = _rango(desde, hasta)
    qs = Venta.objects.filter(punto_venta__empresa=empresa, estado__in=["CER", "ENV"], cerrada__gte=ini, cerrada__lt=fin)
    return qs.filter(punto_venta=punto) if punto else qs


# En el kárdex el costo_total de una salida se guarda positivo: el valor con signo resta las salidas.
VALOR = Sum(Case(When(cantidad__lt=0, then=-F("costo_total")), default=F("costo_total")))


def _valor_inventario(empresa, hasta_dt):
    from .models import MovimientoInventario

    return MovimientoInventario.objects.filter(empresa=empresa, fecha__lt=hasta_dt).aggregate(v=VALOR)["v"] or CERO


def _precio_neto(precio, tarifa_inc, tarifa_iva):
    return (Decimal(precio) / (1 + (Decimal(tarifa_inc) + Decimal(tarifa_iva)) / 100)).quantize(DOS)


def _costo_item(item, cache):
    """Costo de una porción del ítem de carta: su receta costeada o el costo promedio del producto."""
    from .recetas import ErrorCosteo, costear

    if item.pk in cache:
        return cache[item.pk]
    costo = None
    if item.receta_id:
        try:
            c = costear(item.receta)  # food cost = materia prima por porción, a costo promedio de hoy
            costo = (c.subtotal / (c.porciones or 1)).quantize(DOS)
        except ErrorCosteo:
            costo = None
    elif item.producto_id:
        costo = item.producto.costo_promedio
    cache[item.pk] = costo
    return costo


def resumen(empresa, desde, hasta, punto=None):
    """Tablero: ventas, comensales, ticket, food cost teórico y real, prime cost y punto de equilibrio."""
    from contabilidad.models import Movimiento
    from nomina.models import Liquidacion
    from pos.models import ConsumoInventario

    from .models import MovimientoInventario

    ventas = _ventas(empresa, desde, hasta, punto)
    tot = ventas.aggregate(base=Sum("base"), total=Sum("total"), propina=Sum("propina"), personas=Sum("personas"))
    n = ventas.count()
    base = tot["base"] or CERO
    comensales = tot["personas"] or 0
    teorico = ConsumoInventario.objects.filter(venta__in=ventas).aggregate(c=Sum("costo"))["c"] or CERO
    ini, fin = _rango(desde, hasta)
    inicial, final = _valor_inventario(empresa, ini), _valor_inventario(empresa, fin)
    compras = MovimientoInventario.objects.filter(empresa=empresa, fecha__gte=ini, fecha__lt=fin,
                                                  origen__in=["COM", "INI"]).aggregate(v=Sum("costo_total"))["v"] or CERO
    real = inicial + compras - final
    nomina = Liquidacion.objects.filter(periodo__empresa=empresa, periodo__hasta__gte=desde, periodo__hasta__lte=hasta).aggregate(
        d=Sum("devengado"), a=Sum("aportes"), p=Sum("provisiones"))
    costo_laboral = sum((v or CERO for v in nomina.values()), CERO)
    # Gastos fijos de administración y ventas (51 y 52) del periodo, para el punto de equilibrio
    fijos = Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta,
                                      cuenta__codigo__regex=r"^5[12]").aggregate(d=Sum("debito"), c=Sum("credito"))
    gastos_fijos = (fijos["d"] or CERO) - (fijos["c"] or CERO)
    margen_pct = (1 - real / base) if base and real else None
    equilibrio = (gastos_fijos / margen_pct).quantize(Decimal("1")) if margen_pct and margen_pct > 0 and gastos_fijos else None
    return {
        "ventas_netas": base, "ventas_totales": tot["total"] or CERO, "propinas": tot["propina"] or CERO, "cuentas": n,
        "comensales": comensales, "ticket_cuenta": (base / n).quantize(Decimal("1")) if n else CERO,
        "ticket_comensal": (base / comensales).quantize(Decimal("1")) if comensales else CERO,
        "costo_teorico": teorico.quantize(Decimal("1")), "costo_real": real.quantize(Decimal("1")),
        "food_cost_teorico": _pct(teorico, base), "food_cost_real": _pct(real, base),
        "diferencia_costo": (real - teorico).quantize(Decimal("1")), "diferencia_pct": _pct(real - teorico, base),
        "inventario_inicial": inicial, "compras": compras, "inventario_final": final,
        "costo_laboral": costo_laboral, "costo_laboral_pct": _pct(costo_laboral, base),
        "prime_cost": (real + costo_laboral).quantize(Decimal("1")), "prime_cost_pct": _pct(real + costo_laboral, base),
        "gastos_fijos": gastos_fijos, "punto_equilibrio": equilibrio,
        "avisos": ([] if compras or inicial else
                   ["No hay compras ni saldo inicial en el kárdex del periodo: el costo real no es confiable hasta que las compras "
                    "de inventario se causen con XML."]) +
                  ([] if costo_laboral else ["No hay nómina liquidada en el periodo: el prime cost solo incluye materia prima."]),
    }


def ingenieria_menu(empresa, desde, hasta, punto=None):
    """Popularidad × margen de contribución por plato (método Kasavana-Smith) y food cost por plato y categoría."""
    from pos.models import LineaVenta

    lineas = LineaVenta.objects.filter(venta__in=_ventas(empresa, desde, hasta, punto)).select_related(
        "item__categoria", "item__receta", "item__producto")
    platos, cache = {}, {}
    for l in lineas:
        p = platos.setdefault(l.item_id, {"item": l.item, "unidades": CERO, "ventas": CERO})
        p["unidades"] += l.cantidad
        p["ventas"] += _precio_neto(l.precio_unitario, l.tarifa_inc, l.tarifa_iva) * l.cantidad
    filas = []
    for p in platos.values():
        item = p["item"]
        costo = _costo_item(item, cache)
        precio = (p["ventas"] / p["unidades"]).quantize(DOS) if p["unidades"] else CERO
        margen = (precio - costo).quantize(DOS) if costo is not None else None
        filas.append({"item": item.nombre, "categoria": item.categoria.nombre, "unidades": p["unidades"], "ventas": p["ventas"],
                      "precio_neto": precio, "costo": costo, "food_cost": _pct(costo, precio) if costo is not None else None,
                      "margen_unitario": margen, "margen_total": (margen * p["unidades"]).quantize(DOS) if margen is not None else None})
    total_u = sum((f["unidades"] for f in filas), CERO)
    con_margen = [f for f in filas if f["margen_unitario"] is not None]
    margen_prom = (sum((f["margen_total"] for f in con_margen), CERO) / sum((f["unidades"] for f in con_margen), CERO)
                   if con_margen else CERO)
    umbral_popularidad = (total_u / len(filas) * Decimal("0.7")) if filas else CERO  # 70 % del promedio
    for f in filas:
        if f["margen_unitario"] is None:
            f["clase"], f["consejo"] = "Sin costo", "Complete la receta o el costo del producto para clasificarlo."
            continue
        clave = ("A" if f["unidades"] >= umbral_popularidad else "B", "A" if f["margen_unitario"] >= margen_prom else "B")
        f["clase"] = CLASES_MENU[clave]
        f["consejo"] = CONSEJO_MENU[f["clase"]]
    categorias = defaultdict(lambda: {"ventas": CERO, "costo": CERO, "unidades": CERO})
    for f in con_margen:
        c = categorias[f["categoria"]]
        c["ventas"] += f["ventas"]
        c["costo"] += f["costo"] * f["unidades"]
        c["unidades"] += f["unidades"]
    return {"platos": sorted(filas, key=lambda f: -f["ventas"]), "margen_promedio": margen_prom.quantize(DOS),
            "umbral_popularidad": umbral_popularidad.quantize(DOS),
            "categorias": sorted(({"categoria": k, **v, "food_cost": _pct(v["costo"], v["ventas"])} for k, v in categorias.items()),
                                 key=lambda c: -c["ventas"])}


def precios_compra(empresa, desde, hasta, alerta_pct=Decimal("5")):
    """Último costo de compra frente al anterior y al promedio, y las recetas que mueve cada alza."""
    from .models import IngredienteReceta, MovimientoInventario
    from .recetas import ErrorCosteo, costear

    ini, fin = _rango(desde, hasta)
    compras = MovimientoInventario.objects.filter(empresa=empresa, origen="COM", cantidad__gt=0).select_related(
        "producto__producto__unidad").order_by("producto_id", "fecha", "id")
    por_producto = defaultdict(list)
    for m in compras.filter(fecha__lt=fin):
        por_producto[m.producto_id].append(m)
    filas, cache = [], {}
    for pid, movs in por_producto.items():
        ultimo = movs[-1]
        if ultimo.fecha < ini:
            continue  # sin compras en el periodo
        anterior = movs[-2] if len(movs) > 1 else None
        p = ultimo.producto
        var = _pct(ultimo.costo_unitario - anterior.costo_unitario, anterior.costo_unitario) if anterior else None
        fila = {"producto": p.producto.nombre, "unidad": p.producto.unidad.nombre, "ultimo": ultimo.costo_unitario.quantize(DOS),
                "fecha": timezone.localtime(ultimo.fecha).date(), "referencia": ultimo.referencia,
                "anterior": anterior.costo_unitario.quantize(DOS) if anterior else None, "variacion_pct": var,
                "promedio": p.costo_promedio.quantize(DOS), "vs_promedio_pct": _pct(ultimo.costo_unitario - p.costo_promedio, p.costo_promedio),
                "alerta": bool(var is not None and abs(var) >= alerta_pct), "recetas": []}
        if fila["alerta"]:
            for ing in IngredienteReceta.objects.filter(producto=p).select_related("receta"):
                r = ing.receta
                if r.pk not in cache:
                    try:
                        cache[r.pk] = costear(r)
                    except ErrorCosteo:
                        cache[r.pk] = None
                c = cache[r.pk]
                if c is not None:
                    fila["recetas"].append({"receta": r.nombre, "food_cost": c.costo_pct_carta, "costo_porcion": c.costo_porcion,
                                            "sobre_35": bool(c.costo_pct_carta and c.costo_pct_carta > 35)})
        filas.append(fila)
    return {"productos": sorted(filas, key=lambda f: (not f["alerta"], -(abs(f["variacion_pct"] or 0)))), "alerta_pct": alerta_pct}


def rotacion(empresa, desde, hasta, cobertura_dias=7):
    """Rotación y días de inventario por producto y grupo, mermas, y pedido sugerido para la cobertura indicada."""
    from .models import MovimientoInventario, ProductoEmpresa

    ini, fin = _rango(desde, hasta)
    dias = max((hasta - desde).days + 1, 1)
    movs = MovimientoInventario.objects.filter(empresa=empresa)
    antes = {r["producto_id"]: r for r in movs.filter(fecha__lt=ini).values("producto_id").annotate(q=Sum("cantidad"), v=VALOR)}
    hasta_fin = {r["producto_id"]: r for r in movs.filter(fecha__lt=fin).values("producto_id").annotate(q=Sum("cantidad"), v=VALOR)}
    salidas = {r["producto_id"]: r for r in movs.filter(fecha__gte=ini, fecha__lt=fin, cantidad__lt=0, origen__in=["VEN", "CPR", "ENS", "BAJ", "AJU"])
               .values("producto_id").annotate(q=Sum("cantidad"), v=Sum("costo_total"))}
    mermas = {r["producto_id"]: r["v"] for r in movs.filter(fecha__gte=ini, fecha__lt=fin, cantidad__lt=0, origen__in=["BAJ", "AJU"])
              .values("producto_id").annotate(v=Sum("costo_total"))}
    productos = ProductoEmpresa.objects.filter(empresa=empresa, pk__in=set(hasta_fin) | set(salidas)).select_related(
        "producto__grupo", "producto__unidad")
    filas, grupos = [], defaultdict(lambda: {"consumo": CERO, "promedio": CERO, "mermas": CERO, "final": CERO})
    for p in productos:
        v_ini = (antes.get(p.pk) or {}).get("v") or CERO
        v_fin = (hasta_fin.get(p.pk) or {}).get("v") or CERO
        q_fin = (hasta_fin.get(p.pk) or {}).get("q") or CERO
        consumo = (salidas.get(p.pk) or {}).get("v") or CERO  # costo de las salidas (positivo)
        q_consumo = -((salidas.get(p.pk) or {}).get("q") or CERO)
        promedio = (v_ini + v_fin) / 2
        rot = (consumo / promedio).quantize(DOS) if promedio > 0 else None
        diario = q_consumo / dias
        sugerido = max(diario * cobertura_dias - q_fin, CERO).quantize(DOS) if diario > 0 else CERO
        merma = mermas.get(p.pk) or CERO
        filas.append({"producto": p.producto.nombre, "grupo": p.producto.grupo.nombre, "unidad": p.producto.unidad.nombre,
                      "existencia": q_fin.quantize(DOS), "valor": v_fin.quantize(DOS), "consumo": consumo.quantize(DOS),
                      "rotacion": rot, "dias_inventario": (Decimal(dias) / rot).quantize(Decimal("0.1")) if rot else None,
                      "consumo_diario": diario.quantize(Decimal("0.001")), "pedido_sugerido": sugerido, "mermas": merma.quantize(DOS),
                      "sin_movimiento": consumo == 0 and v_fin > 0})
        g = grupos[p.producto.grupo.nombre]
        g["consumo"] += consumo
        g["promedio"] += promedio
        g["mermas"] += merma
        g["final"] += v_fin
    tabla_grupos = []
    for nombre, g in grupos.items():
        rot = (g["consumo"] / g["promedio"]).quantize(DOS) if g["promedio"] > 0 else None
        tabla_grupos.append({"grupo": nombre, "consumo": g["consumo"].quantize(DOS), "valor_final": g["final"].quantize(DOS),
                             "rotacion": rot, "dias_inventario": (Decimal(dias) / rot).quantize(Decimal("0.1")) if rot else None,
                             "mermas": g["mermas"].quantize(DOS)})
    return {"dias": dias, "cobertura_dias": cobertura_dias, "productos": sorted(filas, key=lambda f: -f["consumo"]),
            "grupos": sorted(tabla_grupos, key=lambda g: -g["consumo"]),
            "mermas_total": sum((f["mermas"] for f in filas), CERO),
            "sin_movimiento": [f["producto"] for f in filas if f["sin_movimiento"]]}


def ventas_tiempo(empresa, desde, hasta, punto=None):
    """Ventas, cuentas y comensales por hora, por día de la semana y por canal; tiempos de cocina por estación."""
    from pos.models import Comanda, Venta

    ventas = _ventas(empresa, desde, hasta, punto)
    horas = defaultdict(lambda: {"ventas": CERO, "cuentas": 0, "comensales": 0})
    dias = defaultdict(lambda: {"ventas": CERO, "cuentas": 0, "comensales": 0})
    canales = defaultdict(lambda: {"ventas": CERO, "cuentas": 0, "comensales": 0, "propinas": CERO})
    nombres_canal = dict(Venta.Canal.choices)
    for v in ventas.only("cerrada", "base", "personas", "canal", "propina"):
        local = timezone.localtime(v.cerrada)
        for d in (horas[local.hour], dias[local.weekday()], canales[v.canal]):
            d["ventas"] += v.base
            d["cuentas"] += 1
            d["comensales"] += v.personas
        canales[v.canal]["propinas"] += v.propina
    total = sum((c["ventas"] for c in canales.values()), CERO)
    tiempos = defaultdict(list)
    for c in Comanda.objects.filter(venta__in=ventas, lista__isnull=False).select_related("impresora"):
        tiempos[c.impresora.nombre if c.impresora else "Sin estación"].append((c.lista - c.creada).total_seconds() / 60)
    return {
        "por_hora": [{"hora": h, **horas[h]} for h in sorted(horas)],
        "por_dia": [{"dia": DIAS[d], **dias[d]} for d in sorted(dias)],
        "por_canal": [{"canal": nombres_canal.get(k, k), **v, "participacion": _pct(v["ventas"], total),
                       "ticket_comensal": (v["ventas"] / v["comensales"]).quantize(Decimal("1")) if v["comensales"] else CERO}
                      for k, v in sorted(canales.items(), key=lambda kv: -kv[1]["ventas"])],
        "cocina": [{"estacion": k, "comandas": len(v), "minutos_promedio": round(sum(v) / len(v), 1), "minutos_maximo": round(max(v), 1)}
                   for k, v in sorted(tiempos.items())],
    }


def todos(empresa, desde, hasta, punto=None):
    return {"desde": desde, "hasta": hasta, "resumen": resumen(empresa, desde, hasta, punto),
            "menu": ingenieria_menu(empresa, desde, hasta, punto), "compras": precios_compra(empresa, desde, hasta),
            "inventario": rotacion(empresa, desde, hasta), "tiempo": ventas_tiempo(empresa, desde, hasta, punto)}
