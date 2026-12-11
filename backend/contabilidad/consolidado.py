"""
Estados financieros consolidados de un grupo: varias razones sociales de un mismo dueño (restaurantes, franquicias).

Suma el balance de prueba de cada empresa por cuenta y muestra una columna por empresa. Las operaciones entre empresas
del grupo (saldos con un tercero cuyo NIT es otra empresa del grupo) se listan como recíprocas y, si se pide, se eliminan
del consolidado. Si las recíprocas no cruzan (lo que A le debe a B no es lo que B le cobra a A) se avisa la diferencia.
"""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum

from . import servicios as S
from .models import Movimiento

CERO = Decimal("0")
GRUPOS_EEFF = [("activos", "1", "Activos"), ("pasivos", "2", "Pasivos"), ("patrimonio", "3", "Patrimonio"),
               ("ingresos", "4", "Ingresos"), ("gastos", "5", "Gastos"), ("costos", "6", "Costos de ventas"),
               ("produccion", "7", "Costos de producción")]


def reciprocas(empresas, hasta):
    """Saldos a la fecha de cada empresa con las demás del grupo, por cuenta (naturaleza de la cuenta)."""
    por_nit = {e.nit: e for e in empresas}
    filas = []
    for e in empresas:
        qs = (Movimiento.objects.filter(comprobante__empresa=e, comprobante__fecha__lte=hasta, tercero__nit__in=list(por_nit))
              .exclude(tercero__nit=e.nit).values("cuenta__codigo", "cuenta__nombre", "tercero__nit")
              .annotate(d=Sum("debito"), c=Sum("credito")))
        for r in qs:
            signo = 1 if S.naturaleza_debito(r["cuenta__codigo"]) else -1
            saldo = ((r["d"] or CERO) - (r["c"] or CERO)) * signo
            if saldo:
                filas.append({"empresa_id": e.id, "empresa": e.razon_social, "contraparte": por_nit[r["tercero__nit"]].razon_social,
                              "cuenta": r["cuenta__codigo"], "nombre": r["cuenta__nombre"], "saldo": saldo,
                              "neto_debito": (r["d"] or CERO) - (r["c"] or CERO)})
    # Lo que cada par se debe debe cruzar: la suma débito − crédito entre A y B (en ambas contabilidades) da cero
    pares = defaultdict(lambda: CERO)
    for f in filas:
        pares[tuple(sorted((f["empresa"], f["contraparte"])))] += f["neto_debito"]
    diferencias = [{"entre": list(k), "diferencia": v} for k, v in pares.items() if abs(v) >= 1]
    return filas, diferencias


def consolidar(empresas, desde, hasta, nivel=4, eliminar=False):
    empresas = list(empresas)
    columnas = [{"id": e.id, "empresa": e.razon_social, "nit": e.nit} for e in empresas]
    tabla, nombres = defaultdict(lambda: defaultdict(lambda: CERO)), {}
    for e in empresas:
        filas, _ = S.balance_prueba(e, desde, hasta, nivel=nivel)
        for f in filas:
            tabla[f["codigo"]][e.id] += f["saldo_final"]
            nombres.setdefault(f["codigo"], f["nombre"])
    recip, diferencias = reciprocas(empresas, hasta)
    eliminaciones = defaultdict(lambda: CERO)
    if eliminar:
        for r in recip:
            clave = r["cuenta"] if not nivel or len(r["cuenta"]) <= nivel else r["cuenta"][:nivel]
            eliminaciones[clave] += r["saldo"]
    filas = []
    for codigo in sorted(tabla):
        por = tabla[codigo]
        suma = sum(por.values(), CERO)
        elim = eliminaciones.get(codigo, CERO)
        filas.append({"codigo": codigo, "nombre": nombres.get(codigo, ""), "por_empresa": {str(k): v for k, v in por.items()},
                      "suma": suma, "eliminacion": -elim if elim else CERO, "consolidado": suma - elim})
    resumen = {}
    for clave, prefijo, nombre in GRUPOS_EEFF:  # totales por clase, sumando las cuentas del nivel pedido
        de_clase = [f for f in filas if f["codigo"].startswith(prefijo)]
        por = defaultdict(lambda: CERO)
        for f in de_clase:
            for k, v in f["por_empresa"].items():
                por[k] += v
        resumen[clave] = {"nombre": nombre, "por_empresa": dict(por), "consolidado": sum((f["consolidado"] for f in de_clase), CERO)}
    utilidad = {"consolidado": resumen["ingresos"]["consolidado"] - resumen["gastos"]["consolidado"]
                - resumen["costos"]["consolidado"] - resumen["produccion"]["consolidado"], "por_empresa": {}}
    for c in columnas:
        k = str(c["id"])
        utilidad["por_empresa"][k] = (resumen["ingresos"]["por_empresa"].get(k, CERO) - resumen["gastos"]["por_empresa"].get(k, CERO)
                                      - resumen["costos"]["por_empresa"].get(k, CERO) - resumen["produccion"]["por_empresa"].get(k, CERO))
    resumen["utilidad"] = {"nombre": "Utilidad del periodo", **utilidad}
    return {"desde": desde, "hasta": hasta, "nivel": nivel, "eliminar": eliminar, "empresas": columnas, "filas": filas,
            "resumen": resumen, "reciprocas": recip, "diferencias_reciprocas": diferencias}
