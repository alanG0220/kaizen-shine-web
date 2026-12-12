"""
Sincroniza las resoluciones de numeración con la DIAN (GetNumberingRange, firmado con el certificado de la empresa).

- Lo que la DIAN tiene y Kaizen también (mismo número de resolución y prefijo): actualiza rango, vigencia y clave técnica.
- Lo que la DIAN tiene y Kaizen no: se informa como «nuevo» para agregarlo con un clic indicando el tipo de documento
  (la DIAN no dice si el rango es de factura o de POS electrónico).
- Lo que Kaizen tiene y la DIAN no: se marca para revisar (puede ser de otro software o de habilitación).
Solo tiene sentido en producción: en habilitación la DIAN devuelve rangos de prueba.
"""
from datetime import date

from django.db import transaction

from .models import ConfiguracionEmisor, ResolucionNumeracion, TipoDocumentoElectronico


class SinConexionDIAN(Exception):
    pass


def _fecha(t):
    try:
        return date.fromisoformat(t)
    except (TypeError, ValueError):
        return None


def consultar(empresa):
    from documentos.dian.certificado import SinCertificado, certificado_de

    from .motor import soap

    config = ConfiguracionEmisor.objects.filter(empresa=empresa).first()
    if config is None or not config.software_id:
        raise SinConexionDIAN("Falta el ID del software de la empresa (Facturación electrónica › Configuración).")
    try:
        cert = certificado_de(empresa)
    except SinCertificado as e:
        raise SinConexionDIAN(str(e)) from e
    try:
        return config, soap.rangos_numeracion(empresa.nit, config.software_id, cert, config.ambiente)
    except soap.ErrorDIAN as e:
        raise SinConexionDIAN(str(e)) from e


@transaction.atomic
def sincronizar(empresa, rangos=None, agregar=None):
    """
    Devuelve {"actualizadas", "nuevas": [...], "solo_en_kaizen": [...], "ambiente"}. `agregar` = {(resolución, prefijo): tipo}
    crea esos rangos nuevos con el tipo de documento elegido.
    """
    from .motor.emision import cifrar

    if rangos is None:
        config, rangos = consultar(empresa)
    else:
        config = ConfiguracionEmisor.objects.get(empresa=empresa)
    agregar = agregar or {}
    propias = {(r.numero_resolucion, r.prefijo): r for r in ResolucionNumeracion.objects.filter(emisor=config)}
    vistas, actualizadas, nuevas = set(), 0, []
    for g in rangos:
        clave = (g["numero_resolucion"], g["prefijo"])
        vistas.add(clave)
        r = propias.get(clave)
        if r is None and clave in agregar:
            tipo = agregar[clave]
            if tipo not in TipoDocumentoElectronico.values:
                raise ValueError("Tipo de documento no válido.")
            r = ResolucionNumeracion(emisor=config, tipo_documento=tipo, numero_resolucion=g["numero_resolucion"],
                                     prefijo=g["prefijo"], consecutivo_actual=0)
        if r is None:
            nuevas.append({k: v for k, v in g.items() if k != "clave_tecnica"} | {"tiene_clave": bool(g["clave_tecnica"])})
            continue
        cambios = {"fecha_resolucion": _fecha(g["fecha_resolucion"]) or r.fecha_resolucion, "desde": g["desde"] or r.desde,
                   "hasta": g["hasta"] or r.hasta, "vigencia_desde": _fecha(g["vigencia_desde"]) or r.vigencia_desde,
                   "vigencia_hasta": _fecha(g["vigencia_hasta"]) or r.vigencia_hasta}
        for k, v in cambios.items():
            setattr(r, k, v)
        if g["clave_tecnica"]:
            r.clave_tecnica_cifrada = cifrar(g["clave_tecnica"])
        r.save()
        actualizadas += 1
    solo = [{"id": r.id, "numero_resolucion": r.numero_resolucion, "prefijo": r.prefijo, "tipo": r.get_tipo_documento_display()}
            for k, r in propias.items() if k not in vistas and r.activa]
    return {"actualizadas": actualizadas, "nuevas": nuevas, "solo_en_kaizen": solo, "ambiente": config.get_ambiente_display(),
            "produccion": config.ambiente == "1"}
