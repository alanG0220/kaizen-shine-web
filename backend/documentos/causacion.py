"""
Motor de causación de compras.

Arma el asiento de cada factura, nota o documento soporte:

    Débito   costo / gasto / inventario por línea (la cuenta la da lo aprendido)
             + impoconsumo (INC), que para el comprador es mayor valor del costo
    Débito   IVA descontable, en la cuenta del IVA de esa tarifa en la empresa
    Crédito  retenciones (renta, IVA, ICA), cada una en la cuenta predeterminada de su tarifa
    Crédito  cuenta por pagar al proveedor = débitos − retenciones

Así el asiento siempre cuadra. Las notas crédito invierten débitos y créditos.
Las cuentas las proponen las reglas aprendidas (terceros.aprendizaje); los impuestos
y retenciones nunca se aprenden: se calculan con las tablas de tarifas vigentes.

Sin XML (solo el listado de la DIAN) se causa a nivel de cuenta con los totales del listado. Una compra de
inventario (cuenta 14) sí necesita el XML: se registra por producto para el kárdex y el costo.

Aprobar enseña: si el contador no cambia la cuenta suma una aprobación seguida;
si la cambia, la regla toma la cuenta nueva y vuelve a empezar.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction

from actividad.models import Evento, registrar
from empresas.impuestos import impuesto_para
from empresas.models import CuentaPUC, FormaPago, Impuesto
from terceros.aprendizaje import aprender, sugerir
from terceros.models import ReglaTercero
from tributario.models import Municipio
from tributario.servicios import SinTablaVigente, calcular_retenciones

from .models import Causacion, Documento, MovimientoContable

CERO = Decimal("0")
TOLERANCIA = Decimal("1")  # diferencia de redondeo aceptada contra el XML, en pesos
CONCEPTO_POR_DEFECTO = "COMPRAS_GENERALES"


def pesos(v):
    """$2.380.000 (formato colombiano)."""
    return "$" + f"{Decimal(v):,.0f}".replace(",", ".")


def pct(v):
    """19 · 2,5"""
    return f"{Decimal(v).normalize():f}".replace(".", ",")


class NoSePuedeAprobar(Exception):
    pass


INVENTARIO_SIN_XML = "Compra de inventario: suba el XML para registrarla por producto."


def _es_inventario(cuenta_id):
    return bool(cuenta_id) and CuentaPUC.objects.filter(pk=cuenta_id, codigo__startswith="14").exists()


def _tarifa_iva(base, iva):
    """Tarifa del IVA de un documento sin líneas (listado): la legal más cercana a iva / base."""
    if not base:
        return Decimal("19")
    return min((Decimal("19"), Decimal("5")), key=lambda t: abs(base * t / 100 - iva))


def vigente(documento):
    return documento.causaciones.order_by("-version").first()


def _cuenta_iva(empresa, tarifa):
    return Impuesto.objects.filter(empresa=empresa, tipo="IVA", porcentaje=tarifa, activo=True).select_related("cuenta").first()


def _forma_pago(empresa, documento):
    credito = documento.forma_pago != "1"  # 1 = contado en el XML
    qs = FormaPago.objects.filter(empresa=empresa, es_credito=credito).select_related("cuenta")
    return qs.filter(por_defecto=True).first() or qs.first()


@transaction.atomic
def causar(documento: Documento, usuario=None, concepto=None, cuentas_por_linea=None) -> Causacion:
    """
    Crea una versión nueva de la causación del documento.
    - concepto: código del concepto de retención (si no, el de la regla del proveedor o compras generales).
    - cuentas_por_linea: {linea_id: cuenta_id} para fijar cuentas a mano.
    """
    empresa, tercero = documento.empresa, documento.tercero
    lineas = list(documento.lineas.all())
    avisos = []
    if tercero is None:
        raise NoSePuedeAprobar("El documento no tiene proveedor.")

    sug = sugerir(empresa, tercero, [l.descripcion for l in lineas])
    if not documento.tiene_xml and _es_inventario(sug.cuenta_id):
        raise NoSePuedeAprobar(INVENTARIO_SIN_XML)
    regla = ReglaTercero.objects.filter(empresa=empresa, tercero=tercero, tipo_item="").first()
    concepto = concepto or (regla.concepto_retencion if regla and regla.concepto_retencion else CONCEPTO_POR_DEFECTO)
    centro = documento.sede.centro_costo if documento.sede_id else ""
    cuentas_por_linea = cuentas_por_linea or {}

    anterior = vigente(documento)
    c = Causacion.objects.create(
        documento=documento, version=(anterior.version + 1) if anterior else 1,
        origen=Causacion.Origen.MANUAL if cuentas_por_linea else sug.origen,
        confianza=Decimal(str(sug.confianza)), motivo=sug.motivo[:300], concepto_retencion=concepto, creada_por=usuario,
    )
    movs, orden = [], 0

    def mov(clase, cuenta_id, valor, descripcion, motivo="", linea=None, credito=False):
        nonlocal orden
        orden += 1
        movs.append(MovimientoContable(
            causacion=c, orden=orden, clase=clase, cuenta_id=cuenta_id, tercero=tercero, centro_costo=centro,
            descripcion=descripcion[:300], linea=linea, motivo=motivo[:300],
            debito=CERO if credito else valor, credito=valor if credito else CERO,
        ))

    # ---- Débitos: costo o gasto por línea (+ INC) y el IVA descontable por tarifa
    if not lineas:
        origen = "XML" if documento.tiene_xml else "listado de la DIAN"
        avisos.append("Causada con el listado de la DIAN (sin XML): a nivel de cuenta, sin detalle por producto."
                      if not documento.tiene_xml else "El documento no trae líneas: se causó por el subtotal.")
        mov("GAS", sug.cuenta_id, documento.subtotal + documento.inc, f"Compra según totales del {origen}", sug.motivo)
    por_linea = {i: p for i, p in enumerate(sug.por_linea)}
    iva_por_tarifa = {}
    for i, l in enumerate(lineas):
        cuenta = cuentas_por_linea.get(l.id) or (por_linea.get(i) or {}).get("cuenta_id") or sug.cuenta_id
        motivo = "Fijada por el contador" if l.id in cuentas_por_linea else (
            f"Producto conocido: {por_linea[i]['producto']}" if por_linea.get(i, {}).get("cuenta_id") else sug.motivo)
        mov("GAS", cuenta, l.base + l.inc, l.descripcion, motivo, linea=l)
        if l.iva:
            iva_por_tarifa[l.tarifa_iva] = iva_por_tarifa.get(l.tarifa_iva, CERO) + l.iva
    if not lineas and documento.iva:
        iva_por_tarifa[_tarifa_iva(documento.subtotal, documento.iva)] = documento.iva
    for tarifa, valor in sorted(iva_por_tarifa.items()):
        imp = _cuenta_iva(empresa, tarifa)
        if imp is None or imp.cuenta_id is None:
            avisos.append(f"La empresa no tiene configurado el IVA del {pct(tarifa)} % con su cuenta.")
        mov("IVA", imp.cuenta_id if imp else None, valor, f"IVA descontable {pct(tarifa)} %")
    debitos = sum((m.debito for m in movs), CERO)

    # ---- Créditos: retenciones calculadas con la tabla vigente a la fecha del documento
    retenciones = CERO
    base = sum((l.base for l in lineas), CERO) or documento.subtotal
    iva_total = sum(iva_por_tarifa.values(), CERO)
    municipio = Municipio.objects.filter(codigo_dane=documento.sede.municipio).first() if documento.sede_id else None
    try:
        if documento.fecha is None:
            raise SinTablaVigente("el documento no tiene fecha. Vuelva a cargar el listado de la DIAN o el XML para traerla.")
        r = calcular_retenciones(empresa, tercero, documento.fecha, base, iva_total, concepto, municipio)
        avisos.extend(r.avisos)
        for ret in r.retenciones:
            if not ret.aplica:
                continue
            imp = impuesto_para(empresa, ret.clave)
            mov("RET", imp.cuenta_id, ret.valor, imp.nombre, ret.motivo, credito=True)
            retenciones += ret.valor
    except SinTablaVigente as e:
        avisos.append(f"No se calcularon retenciones: {e}")
    except ValueError as e:
        avisos.append(f"Retención sin tarifa legal: {e}")

    # ---- Crédito: cuenta por pagar (cierra el asiento)
    fp = _forma_pago(empresa, documento)
    if fp is None or fp.cuenta_id is None:
        avisos.append("La empresa no tiene forma de pago con cuenta para esta compra (crédito o contado).")
    mov("CXP", fp.cuenta_id if fp else None, debitos - retenciones,
        f"{'Proveedor' if documento.forma_pago != '1' else 'Pago de contado'} {documento.prefijo}{documento.numero}",
        credito=True)

    # Las notas crédito devuelven la compra: se invierte el asiento
    if documento.tipo == Documento.Tipo.NOTA_CREDITO:
        for m in movs:
            m.debito, m.credito = m.credito, m.debito

    esperado = documento.subtotal + documento.iva + documento.inc
    if esperado and abs(debitos - esperado) > TOLERANCIA:
        avisos.append(f"Las líneas suman {pesos(debitos)} y el XML {pesos(esperado)}: revise descuentos o cargos.")
    if documento.retenciones_informadas and abs(documento.retenciones_informadas - retenciones) > TOLERANCIA:
        avisos.append(f"El proveedor informó retenciones por {pesos(documento.retenciones_informadas)} "
                      f"y el cálculo da {pesos(retenciones)}.")
    sin_cuenta = [m for m in movs if m.cuenta_id is None]
    if any(m.clase == "GAS" for m in sin_cuenta):
        avisos.append("Hay líneas sin cuenta: elija la cuenta o espere la propuesta de la IA.")

    MovimientoContable.objects.bulk_create(movs)
    c.completa = not sin_cuenta
    c.avisos = "\n".join(dict.fromkeys(avisos))
    c.save(update_fields=["completa", "avisos"])

    documento.estado = Documento.Estado.APROBADO if (sug.aprobar_directo and c.completa and not cuentas_por_linea) \
        else Documento.Estado.PROPUESTO
    documento.motivo_pendiente = ""
    documento.save(update_fields=["estado", "motivo_pendiente"])
    return c


@dataclass
class Totales:
    debitos: Decimal = CERO
    creditos: Decimal = CERO
    faltan_cuentas: list = field(default_factory=list)

    @property
    def cuadra(self):
        return self.debitos == self.creditos


def totales(causacion):
    t = Totales()
    for m in causacion.movimientos.all():
        t.debitos += m.debito
        t.creditos += m.credito
        if m.cuenta_id is None:
            t.faltan_cuentas.append(m.descripcion)
    return t


@transaction.atomic
def aprobar(documento: Documento, usuario, cambios=None, revisar_solo=False, registrar_evento=True):
    """
    Aprueba (o solo marca revisado) la causación vigente.
    cambios = {movimiento_id: cuenta_id} para corregir cuentas de costo o gasto antes de aprobar.
    Enseña al sistema: corrección → la regla cambia de cuenta y reinicia su racha.
    """
    c = vigente(documento)
    if c is None:
        raise NoSePuedeAprobar("El documento no tiene causación.")
    if documento.estado == Documento.Estado.EXPORTADO:
        raise NoSePuedeAprobar("El documento ya se exportó al programa contable.")
    empresa = documento.empresa
    corregida = False
    for mov_id, cuenta_id in (cambios or {}).items():
        m = c.movimientos.filter(pk=mov_id).first()
        if m is None:
            raise NoSePuedeAprobar(f"El movimiento {mov_id} no es de este documento.")
        if not CuentaPUC.objects.filter(pk=cuenta_id, empresa=empresa, movimiento=True, activa=True).exists():
            raise NoSePuedeAprobar("La cuenta no existe en el plan de cuentas de la empresa o no acepta movimiento.")
        if m.clase != "GAS":
            raise NoSePuedeAprobar("Solo se cambian a mano las cuentas de costo o gasto; impuestos y retenciones "
                                   "vienen de la parametrización.")
        if not documento.tiene_xml and _es_inventario(int(cuenta_id)):
            raise NoSePuedeAprobar(INVENTARIO_SIN_XML)
        if m.cuenta_id != int(cuenta_id):
            corregida = corregida or m.cuenta_id is not None
            m.cuenta_id = int(cuenta_id)
            m.motivo = "Corregida por el contador" if corregida else "Asignada por el contador"
            m.save(update_fields=["cuenta", "motivo"])
    t = totales(c)
    if t.faltan_cuentas:
        raise NoSePuedeAprobar(f"Faltan cuentas en: {', '.join(t.faltan_cuentas[:3])}.")
    if not t.cuadra:
        raise NoSePuedeAprobar(f"El asiento no cuadra: débitos {pesos(t.debitos)} y créditos {pesos(t.creditos)}.")
    c.completa = True
    c.save(update_fields=["completa"])

    if revisar_solo:
        documento.estado = Documento.Estado.REVISADO
        documento.save(update_fields=["estado"])
        registrar(usuario, Evento.Accion.CORREGIR if cambios else Evento.Accion.MARCAR_REVISADO, empresa, documento)
        return c

    # Lo que enseña: la cuenta de costo o gasto de mayor valor y las descripciones de las líneas
    gastos = list(c.movimientos.filter(clase="GAS"))
    principal = max(gastos, key=lambda m: m.debito + m.credito)
    aprender(empresa, documento.tercero, principal.cuenta, usuario,
             descripciones=[m.descripcion for m in gastos], corregida=corregida,
             concepto_retencion=c.concepto_retencion)
    documento.estado = Documento.Estado.APROBADO
    documento.save(update_fields=["estado"])
    from contabilidad.origenes import publicar

    publicar(f"documentos.causacion:{c.pk}", usuario)
    if registrar_evento:
        registrar(usuario, Evento.Accion.APROBAR, empresa, documento, detalle="con corrección" if corregida else "")
    return c


def aprobar_lote(empresa, ids, usuario):
    """Aprueba varios documentos sin cambios. Devuelve los aprobados y los que no se pudieron, con el motivo."""
    aprobados, errores = [], {}
    for d in Documento.objects.filter(empresa=empresa, pk__in=ids):
        try:
            aprobar(d, usuario, registrar_evento=False)
            aprobados.append(d.id)
        except NoSePuedeAprobar as e:
            errores[d.id] = str(e)
    faltantes = set(ids) - set(aprobados) - set(errores)
    for i in faltantes:
        errores[i] = "Documento no encontrado en esta empresa."
    if aprobados:
        registrar(usuario, Evento.Accion.APROBAR, empresa, cantidad=len(aprobados), detalle="aprobación en lote")
    return aprobados, errores


def causar_pendientes(empresa, usuario=None):
    """
    Causa los documentos importados de la empresa (con XML o solo del listado) y los que esperaban el XML.
    Los que fallan quedan pendientes con su motivo (p. ej. inventario sin XML).
    """
    from django.db.models import Q

    hechos, pendientes = 0, 0
    qs = Documento.objects.filter(
        Q(estado=Documento.Estado.IMPORTADO) | Q(estado=Documento.Estado.PENDIENTE, motivo_pendiente="Falta XML"),
        empresa=empresa,
    )
    for d in qs:
        try:
            causar(d, usuario)
            hechos += 1
        except NoSePuedeAprobar as e:
            d.estado, d.motivo_pendiente = Documento.Estado.PENDIENTE, str(e)[:200]
            d.save(update_fields=["estado", "motivo_pendiente"])
            pendientes += 1
    return {"causados": hechos, "pendientes": pendientes}
