"""
Consulta de tarifas vigentes y cálculo de retenciones (código determinístico, nunca IA).

calcular_retenciones() devuelve cada retención con su base, tarifa, valor y el MOTIVO
legible (por qué aplica o por qué no), para que el contador lo vea en la bandeja.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from .models import ConceptoRetencion, TablaTarifas, TarifaICA

CERO = Decimal(0)


class SinTablaVigente(Exception):
    pass


def tabla_vigente(fecha: date, municipio=None, solo_validadas=True):
    qs = TablaTarifas.objects.filter(vigente_desde__lte=fecha).filter(
        models_q_hasta(fecha)
    )
    if municipio is None:
        qs = qs.filter(alcance=TablaTarifas.Alcance.NACIONAL)
    else:
        qs = qs.filter(alcance=TablaTarifas.Alcance.MUNICIPAL, municipio=municipio)
    if solo_validadas:
        qs = qs.filter(estado=TablaTarifas.Estado.VALIDADA)
    t = qs.order_by("-vigente_desde").first()
    if t is None:
        donde = f"municipal de {municipio}" if municipio else "nacional"
        estado = "validada " if solo_validadas else ""
        raise SinTablaVigente(f"No hay tabla {donde} {estado}vigente para {fecha}.")
    return t


def models_q_hasta(fecha):
    from django.db.models import Q

    return Q(vigente_hasta__isnull=True) | Q(vigente_hasta__gte=fecha)


@transaction.atomic
def nueva_version(tabla: TablaTarifas, vigente_desde: date, nombre: str, norma: str, uvt=None):
    """Copia una tabla con sus conceptos y tarifas como BORRADOR para el siguiente cambio normativo."""
    nueva = TablaTarifas.objects.get(pk=tabla.pk)
    nueva.pk = None
    nueva.id = None
    nueva.nombre, nueva.norma, nueva.vigente_desde, nueva.vigente_hasta = nombre, norma, vigente_desde, None
    nueva.estado, nueva.validada_por, nueva.validada_en = TablaTarifas.Estado.BORRADOR, None, None
    if uvt:
        nueva.uvt = uvt
    nueva.save()
    for c in tabla.conceptos.all():
        c.pk = c.id = None
        c.tabla = nueva
        c.save()
    for t in tabla.tarifas_ica.all():
        t.pk = t.id = None
        t.tabla = nueva
        t.save()
    for t in tabla.tarifas_impuesto.all():
        t.pk = t.id = None
        t.tabla = nueva
        t.save()
    return nueva


@transaction.atomic
def validar(tabla: TablaTarifas, usuario):
    """Pone una tabla en uso. Si la anterior validada sigue abierta, la cierra el día antes."""
    from datetime import timedelta

    anterior = TablaTarifas.objects.filter(
        alcance=tabla.alcance, municipio=tabla.municipio, estado=TablaTarifas.Estado.VALIDADA,
        vigente_desde__lt=tabla.vigente_desde, vigente_hasta__isnull=True,
    ).exclude(pk=tabla.pk).first()
    if anterior:
        anterior.vigente_hasta = tabla.vigente_desde - timedelta(days=1)
        anterior.save()
    tabla.estado = TablaTarifas.Estado.VALIDADA
    tabla.validada_por, tabla.validada_en = usuario, timezone.now()
    tabla.full_clean()
    tabla.save()
    return tabla


# ---------------------------------------------------------------- cálculo


@dataclass
class Retencion:
    tipo: str  # RENTA, IVA, ICA
    aplica: bool
    base: Decimal = CERO
    tarifa: Decimal = CERO  # % para renta/IVA, por mil para ICA
    valor: Decimal = CERO
    concepto: str = ""
    motivo: str = ""
    norma: str = ""
    cuenta_puc: str = ""  # cuenta (o grupo) PUC predeterminada por la tabla legal
    clave: str = ""  # identifica la tarifa legal: une el cálculo con el impuesto de la empresa
    municipio: str = ""  # código DANE (solo ICA)


@dataclass
class ResultadoRetenciones:
    retenciones: list = field(default_factory=list)
    avisos: list = field(default_factory=list)

    @property
    def total(self):
        return sum((r.valor for r in self.retenciones if r.aplica), CERO)


def _redondear(v):
    return Decimal(v).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def _responsabilidades(tercero):
    return {r.strip().upper() for r in (tercero.responsabilidades or "").split(";") if r.strip()}


def _p(v):
    """$2.000.000"""
    return "$" + f"{Decimal(v):,.0f}".replace(",", ".")


def _n(v):
    """2,5 · 13,8 · 27"""
    return f"{Decimal(v).normalize():f}".replace(".", ",")


def clave_legal(tipo, tarifa, concepto="", municipio=""):
    """
    Llave estable de una tarifa legal: RTF:COMPRAS_GENERALES:2.50 · RIV:15.00 · RIC:11001:13.800.
    Une el cálculo con el impuesto configurado en la empresa, para que cada tarifa
    tenga siempre su propia cuenta (nunca una cuenta de otra tarifa).
    """
    if tipo == "RTF":
        return f"RTF:{concepto}:{Decimal(tarifa):.2f}"
    if tipo == "RIC":
        return f"RIC:{municipio}:{Decimal(tarifa):.3f}"
    return f"{tipo}:{Decimal(tarifa):.2f}"


def calcular_retenciones(empresa, tercero, fecha, base, iva=CERO, concepto_codigo="COMPRAS_GENERALES",
                         municipio=None, solo_validadas=True) -> ResultadoRetenciones:
    """
    Retención en la fuente, ReteIVA y ReteICA de una compra.
    - base: valor antes de IVA de la factura (o de las líneas del concepto).
    - municipio: dónde se causa el ICA (normalmente el de la sede de la empresa).
    """
    base, iva = Decimal(base), Decimal(iva)
    r = ResultadoRetenciones()
    resp = _responsabilidades(tercero)
    nal = tabla_vigente(fecha, solo_validadas=solo_validadas)
    if tercero.faltantes:
        r.avisos.append(f"Ficha del proveedor incompleta (falta {', '.join(tercero.faltantes)}): revise las retenciones.")

    # ---- Retención en la fuente (renta)
    concepto = ConceptoRetencion.objects.filter(tabla=nal, codigo=concepto_codigo).first()
    if concepto is None:
        r.avisos.append(f"El concepto {concepto_codigo} no existe en la tabla {nal}.")
    else:
        base_min = nal.pesos(concepto.base_minima_uvt)
        declarante = tercero.declarante if tercero.declarante is not None else True
        tarifa = concepto.tarifa_declarante if declarante else concepto.tarifa_no_declarante
        ret = Retencion("RENTA", False, base, tarifa, CERO, concepto.nombre, "", nal.norma,
                        cuenta_puc=concepto.cuenta_puc, clave=clave_legal("RTF", tarifa, concepto=concepto.codigo))
        if empresa.regimen_simple:
            ret.motivo = "La empresa pertenece al régimen simple: no practica retención en la fuente."
        elif not empresa.agente_retencion:
            ret.motivo = "La empresa no es agente de retención en la fuente."
        elif "O-15" in resp:
            ret.motivo = "El proveedor es autorretenedor (O-15)."
        elif "O-47" in resp:
            ret.motivo = "El proveedor pertenece al régimen simple (O-47)."
        elif base < base_min:
            ret.motivo = f"Base {_p(base)} menor que la mínima de {_n(concepto.base_minima_uvt)} UVT ({_p(base_min)})."
        else:
            ret.aplica, ret.valor = True, _redondear(base * tarifa / 100)
            ret.motivo = (f"{concepto.nombre}: {_n(tarifa)} % ({'declarante' if declarante else 'no declarante'}) "
                          f"sobre {_p(base)}; base mínima {_n(concepto.base_minima_uvt)} UVT.")
            if tercero.declarante is None:
                r.avisos.append("No se sabe si el proveedor es declarante: se usó la tarifa de declarante. Confírmelo en su ficha.")
        r.retenciones.append(ret)

    # ---- ReteIVA
    if iva > 0:
        rv = Retencion("IVA", False, iva, nal.reteiva_porcentaje or CERO, CERO, "ReteIVA", "", nal.norma,
                       cuenta_puc=nal.cuenta_reteiva, clave=clave_legal("RIV", nal.reteiva_porcentaje or CERO))
        base_min_iva = nal.pesos(concepto.base_minima_uvt) if concepto else CERO
        if not empresa.agente_retencion_iva:
            rv.motivo = "La empresa no es agente de retención de IVA."
        elif "O-13" in resp and empresa.gran_contribuyente:
            rv.motivo = "Empresa y proveedor son grandes contribuyentes: no hay ReteIVA entre ellos."
        elif "O-13" in resp:
            rv.motivo = "El proveedor es gran contribuyente (O-13): no se le practica ReteIVA."
        elif "O-47" in resp:
            rv.motivo = "El proveedor pertenece al régimen simple (O-47)."
        elif not nal.reteiva_porcentaje:
            rv.motivo = "La tabla vigente no define el porcentaje de ReteIVA."
        elif base < base_min_iva:
            rv.motivo = f"La compra ({_p(base)}) no supera la base mínima ({_p(base_min_iva)})."
        else:
            rv.aplica, rv.valor = True, _redondear(iva * nal.reteiva_porcentaje / 100)
            rv.motivo = f"{_n(nal.reteiva_porcentaje)} % del IVA ({_p(iva)})."
        r.retenciones.append(rv)

    # ---- ReteICA
    if municipio is not None:
        ri = Retencion("ICA", False, base, CERO, CERO, "ReteICA", "")
        codigos = [c.strip() for c in (empresa.municipios_ica or "").split(",") if c.strip()]
        if municipio.codigo_dane not in codigos:
            ri.motivo = f"La empresa no está marcada como agente de ReteICA en {municipio.nombre}."
            r.retenciones.append(ri)
            return r
        try:
            mun = tabla_vigente(fecha, municipio, solo_validadas)
        except SinTablaVigente as e:
            r.avisos.append(str(e))
            return r
        ri.norma = mun.norma
        tarifa = TarifaICA.objects.filter(tabla=mun, codigo_actividad=tercero.ciiu).first() if tercero.ciiu else None
        es_servicio = concepto is not None and concepto.tipo != ConceptoRetencion.Tipo.COMPRA
        if tarifa:
            por_mil, ri.concepto = tarifa.tarifa_por_mil, f"ReteICA {tarifa.codigo_actividad} {tarifa.descripcion}"
        else:
            por_mil = mun.tarifa_residual_servicios if es_servicio else mun.tarifa_residual_comercio
            ri.concepto = "ReteICA tarifa residual"
            r.avisos.append("Actividad del proveedor sin tarifa ICA específica: se usó la tarifa residual. Revise su CIIU.")
        base_uvt = mun.reteica_base_servicios_uvt if es_servicio else mun.reteica_base_compras_uvt
        base_min = mun.pesos(base_uvt or 0, nal.uvt)
        ri.tarifa = por_mil or CERO
        ri.cuenta_puc, ri.municipio = mun.cuenta_reteica or "2368", municipio.codigo_dane
        ri.clave = clave_legal("RIC", ri.tarifa, municipio=municipio.codigo_dane)
        if mun.reteica_excluye_regimen_simple and "O-47" in resp:
            ri.motivo = "El proveedor pertenece al régimen simple: no se le practica ReteICA en este municipio."
        elif not por_mil:
            ri.motivo = "No hay tarifa ICA definida para esta actividad."
        elif base < base_min:
            ri.motivo = f"Base {_p(base)} menor que la mínima de {_n(base_uvt)} UVT ({_p(base_min)})."
        else:
            ri.aplica, ri.valor = True, _redondear(base * por_mil / 1000)
            ri.motivo = f"{_n(por_mil)} por mil sobre {_p(base)} ({municipio.nombre})."
        r.retenciones.append(ri)
    return r
