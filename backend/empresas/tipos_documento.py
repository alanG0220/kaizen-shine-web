"""
Catálogo de tipos de documento de Kaizen, por área del programa.

Se tomó como referencia lo que manejan SIIGO Nube y World Office (ventas, compras y
gastos, tesorería, nómina e inventario) y los documentos electrónicos de la DIAN, y
se mejora en tres cosas:

1. Cada tipo declara qué afecta (cartera, cuentas por pagar, caja y bancos,
   inventario, costo, nómina) y si es electrónico ante la DIAN con su código. Así el
   sistema sabe qué validar sin depender de que alguien lo configure bien a mano.
2. Los documentos no contables (cotización, orden de compra, remisión) viven en el
   mismo catálogo, para enlazar el ciclo completo: orden → factura → pago.
3. El catálogo es datos, no pantallas: se amplía agregando una línea, y cada empresa
   crea sus tipos (con su código de SIIGO/World Office) desde aquí.

Códigos DIAN: anexos técnicos de facturación electrónica (01, 02, 03, 91, 92),
documento soporte (05, 95), documento equivalente POS (20) y nómina electrónica
(102, 103). Verificar contra el anexo técnico vigente antes de transmitir.
"""
from dataclasses import dataclass, field, replace

from . import modulos


class Area:
    FACTURACION = "Facturación y ventas"
    CONTABILIDAD = "Contabilidad, compras y tesorería"
    NOMINA = "Nómina"
    COSTOS = "Costos e inventario"


# Efectos
CXC = "cartera"  # cuentas por cobrar a clientes
CXP = "cuentas por pagar"
CAJA = "caja y bancos"
INV = "inventario"
COSTO = "costo"
NOM = "nómina"
CONT = "contabilidad"  # movimiento contable directo


@dataclass(frozen=True)
class ClaseDocumento:
    codigo: str
    nombre: str
    area: str
    contable: bool = True
    codigo_dian: str = ""  # tipo de documento electrónico DIAN, vacío si no se transmite
    efectos: tuple = field(default_factory=tuple)
    nota: str = ""
    modulo: str = ""  # módulo comercial que lo habilita (se completa abajo por área)

    @property
    def electronico(self):
        return bool(self.codigo_dian)


CATALOGO = [
    # ------------------------------------------------------------------ Facturación y ventas
    ClaseDocumento("FV", "Factura electrónica de venta", Area.FACTURACION, codigo_dian="01", efectos=(CXC, INV, COSTO)),
    ClaseDocumento("FEX", "Factura electrónica de exportación", Area.FACTURACION, codigo_dian="02", efectos=(CXC, INV, COSTO)),
    ClaseDocumento("FCT", "Factura de talonario por contingencia", Area.FACTURACION, codigo_dian="03", efectos=(CXC, INV, COSTO),
                   nota="Se transmite a la DIAN cuando se supera la contingencia."),
    ClaseDocumento("POS", "Documento equivalente electrónico POS", Area.FACTURACION, codigo_dian="20", efectos=(CAJA, INV, COSTO),
                   nota="Ventas de restaurante y punto de venta (InTuPOS)."),
    ClaseDocumento("NCV", "Nota crédito de venta", Area.FACTURACION, codigo_dian="91", efectos=(CXC, INV, COSTO)),
    ClaseDocumento("NDV", "Nota débito de venta", Area.FACTURACION, codigo_dian="92", efectos=(CXC,)),
    ClaseDocumento("RC", "Recibo de caja", Area.FACTURACION, efectos=(CXC, CAJA), nota="Recaudo de cartera y anticipos de clientes."),
    ClaseDocumento("COT", "Cotización", Area.FACTURACION, contable=False),
    ClaseDocumento("REM", "Remisión", Area.FACTURACION, contable=False, efectos=(INV,),
                   nota="Despacho sin factura; se factura después."),
    # ------------------------------------------------------------------ Contabilidad, compras y tesorería
    ClaseDocumento("FC", "Factura de compra", Area.CONTABILIDAD, efectos=(CXP, INV),
                   nota="Factura electrónica recibida del proveedor; eventos RADIAN 030–033."),
    ClaseDocumento("NC", "Nota crédito de compra", Area.CONTABILIDAD, efectos=(CXP, INV)),
    ClaseDocumento("ND", "Nota débito de compra", Area.CONTABILIDAD, efectos=(CXP,)),
    ClaseDocumento("DS", "Documento soporte (compras a no obligados)", Area.CONTABILIDAD, codigo_dian="05", efectos=(CXP, INV)),
    ClaseDocumento("NAS", "Nota de ajuste al documento soporte", Area.CONTABILIDAD, codigo_dian="95", efectos=(CXP, INV)),
    ClaseDocumento("OC", "Orden de compra", Area.CONTABILIDAD, contable=False,
                   nota="Se cruza con la factura recibida para validar cantidades y precios."),
    ClaseDocumento("IMP", "Importación / nacionalización", Area.CONTABILIDAD, efectos=(CXP, INV)),
    ClaseDocumento("CE", "Comprobante de egreso", Area.CONTABILIDAD, efectos=(CXP, CAJA),
                   nota="Pago a proveedores, anticipos y gastos de caja."),
    ClaseDocumento("NB", "Nota bancaria", Area.CONTABILIDAD, efectos=(CAJA, CONT),
                   nota="Gastos bancarios, GMF, intereses y traslados entre cuentas; apoya la conciliación."),
    ClaseDocumento("CC", "Comprobante contable (nota de contabilidad)", Area.CONTABILIDAD, efectos=(CONT,)),
    ClaseDocumento("DEP", "Depreciación y amortización", Area.CONTABILIDAD, efectos=(CONT,)),
    ClaseDocumento("SI", "Saldos iniciales", Area.CONTABILIDAD, efectos=(CONT,)),
    ClaseDocumento("CIE", "Cierre contable", Area.CONTABILIDAD, efectos=(CONT,)),
    # ------------------------------------------------------------------ Nómina
    ClaseDocumento("NE", "Nómina electrónica individual", Area.NOMINA, codigo_dian="102", efectos=(NOM,)),
    ClaseDocumento("NAN", "Nota de ajuste de nómina electrónica", Area.NOMINA, codigo_dian="103", efectos=(NOM,),
                   nota="Reemplaza o elimina una nómina transmitida."),
    ClaseDocumento("LN", "Liquidación de nómina (contabilización)", Area.NOMINA, efectos=(NOM, CXP)),
    ClaseDocumento("PSS", "Planilla de seguridad social y parafiscales (PILA)", Area.NOMINA, efectos=(NOM, CXP)),
    ClaseDocumento("PRV", "Provisión de prestaciones sociales", Area.NOMINA, efectos=(NOM,)),
    ClaseDocumento("LC", "Liquidación de contrato", Area.NOMINA, efectos=(NOM, CXP)),
    # ------------------------------------------------------------------ Costos e inventario
    ClaseDocumento("EI", "Entrada de inventario", Area.COSTOS, efectos=(INV,), nota="Ingresos sin factura: donaciones, consignación, devoluciones."),
    ClaseDocumento("SC", "Salida por consumo interno", Area.COSTOS, efectos=(INV, COSTO)),
    ClaseDocumento("TR", "Traslado entre bodegas", Area.COSTOS, efectos=(INV,), nota="Entre bodegas o puntos de venta de la misma empresa."),
    ClaseDocumento("PRD", "Producción por receta (ensamble)", Area.COSTOS, efectos=(INV, COSTO),
                   nota="Consume insumos según la receta y da entrada al producto preparado."),
    ClaseDocumento("BAJ", "Baja y merma", Area.COSTOS, efectos=(INV, COSTO)),
    ClaseDocumento("AJI", "Ajuste por conteo físico", Area.COSTOS, efectos=(INV, COSTO)),
    ClaseDocumento("CV", "Costo de ventas (cierre de costo)", Area.COSTOS, efectos=(COSTO, CONT),
                   nota="Costo teórico por receta vs. costo real del periodo."),
]

_MODULO_POR_AREA = {Area.FACTURACION: modulos.FACTURACION, Area.CONTABILIDAD: modulos.CONTABILIDAD,
                    Area.NOMINA: modulos.NOMINA, Area.COSTOS: modulos.COSTOS}
_MODULO_ESPECIAL = {"POS": modulos.POS}  # el POS se vende solo
CATALOGO = [replace(c, modulo=_MODULO_ESPECIAL.get(c.codigo, _MODULO_POR_AREA[c.area])) for c in CATALOGO]

POR_CODIGO = {c.codigo: c for c in CATALOGO}
CHOICES = [(c.codigo, c.nombre) for c in CATALOGO]


def por_area():
    areas = {}
    for c in CATALOGO:
        areas.setdefault(c.area, []).append(c)
    return areas


def crear_tipos(empresa, areas=None):
    """
    Crea en la empresa un tipo por cada clase del catálogo (o de las áreas pedidas),
    solo de los módulos que la empresa tiene contratados. No duplica.
    """
    from .models import TipoComprobante

    contratados = modulos.activos(empresa)
    creados = []
    for c in CATALOGO:
        if (areas and c.area not in areas) or c.modulo not in contratados:
            continue
        if TipoComprobante.objects.filter(empresa=empresa, clase=c.codigo).exists():
            continue
        creados.append(TipoComprobante.objects.create(
            empresa=empresa, clase=c.codigo, codigo_programa=c.codigo, nombre=c.nombre, por_defecto=True,
        ))
    return creados
