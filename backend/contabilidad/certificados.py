"""
Certificados de retención para proveedores (art. 381 del Estatuto Tributario y decretos que lo reglamentan).

Salen de la contabilidad: lo acreditado a la 2365 (retención en la fuente, sin salarios ni autorretenciones), la 2367
(retención de IVA) y la 2368 (retención de ICA) con tercero. La base es lo que el mismo comprobante llevó al gasto,
costo o activo (o al IVA descontable, en la retención de IVA). Se agrupa por tercero y por concepto (subcuenta).
"""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q

from .models import Comprobante, Movimiento

CERO = Decimal("0")
TIPOS = {
    "fuente": {"nombre": "Retención en la fuente", "prefijo": "2365", "excluir": ("236505", "236575"),
               "bases": ("5", "6", "7", "14", "15", "16", "17")},
    "iva": {"nombre": "Retención de IVA", "prefijo": "2367", "excluir": (), "bases": ("2408",)},
    "ica": {"nombre": "Retención de industria y comercio (ICA)", "prefijo": "2368", "excluir": (),
            "bases": ("5", "6", "7", "14", "15", "16", "17")},
}


def _retenciones(empresa, tipo, desde, hasta, tercero=None):
    t = TIPOS[tipo]
    qs = (Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__estado=Comprobante.Estado.CONTABILIZADO,
                                    comprobante__fecha__range=(desde, hasta), cuenta__codigo__startswith=t["prefijo"],
                                    tercero__isnull=False)
          .exclude(comprobante__clase="ANU").select_related("cuenta", "tercero", "comprobante"))
    for x in t["excluir"]:
        qs = qs.exclude(cuenta__codigo__startswith=x)
    if tercero:
        qs = qs.filter(tercero=tercero)
    return list(qs)


def _base(comprobante_id, tercero_id, prefijos):
    q = Q()
    for p in prefijos:
        q |= Q(cuenta__codigo__startswith=p)
    movs = Movimiento.objects.filter(q, comprobante_id=comprobante_id).filter(Q(tercero_id=tercero_id) | Q(tercero__isnull=True))
    return sum((m.debito - m.credito for m in movs), CERO)


def calcular(empresa, tipo, desde, hasta, tercero=None):
    """{tercero_id: {"tercero", "conceptos": {nombre: {"base", "retenido"}}, "base", "retenido"}}"""
    from empresas.models import CuentaPUC

    t = TIPOS[tipo]
    nombres = {c.codigo: c.nombre for c in CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=t["prefijo"])}
    datos = defaultdict(lambda: {"conceptos": defaultdict(lambda: {"base": CERO, "retenido": CERO})})
    vistos = set()
    for m in _retenciones(empresa, tipo, desde, hasta, tercero):
        valor = m.credito - m.debito
        concepto = nombres.get(m.cuenta.codigo[:6]) or m.cuenta.nombre
        d = datos[m.tercero_id]
        d["tercero"] = m.tercero
        c = d["conceptos"][concepto]
        c["retenido"] += valor
        clave = (m.comprobante_id, m.tercero_id, concepto)
        if clave not in vistos:  # la base del comprobante se cuenta una vez por concepto
            vistos.add(clave)
            base = _base(m.comprobante_id, m.tercero_id, t["bases"])
            c["base"] += base if valor >= 0 else -base
    salida = {}
    for tid, d in datos.items():
        conceptos = [{"concepto": k, "base": v["base"], "retenido": v["retenido"],
                      "tarifa": round(float(v["retenido"] / v["base"] * 100), 2) if v["base"] else None}
                     for k, v in sorted(d["conceptos"].items()) if v["retenido"]]
        retenido = sum((c["retenido"] for c in conceptos), CERO)
        if retenido:
            salida[tid] = {"tercero": d["tercero"], "conceptos": conceptos, "retenido": retenido,
                           "base": sum((c["base"] for c in conceptos), CERO)}
    return salida


def retenedor(empresa):
    from terceros.models import Tercero
    from tributario.models import Municipio

    t = Tercero.objects.filter(nit=empresa.nit).first()
    municipio = Municipio.objects.filter(codigo_dane=t.municipio).first() if t and t.municipio else None
    return {"nombre": empresa.razon_social, "nit": empresa.nit, "dv": empresa.dv or "",
            "direccion": t.direccion if t else "", "ciudad": municipio.nombre if municipio else "",
            "departamento": municipio.departamento if municipio else ""}
