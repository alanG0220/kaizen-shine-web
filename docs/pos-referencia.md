# Siigo POS GastroBar como referencia — y el POS de Kaizen

Recorrido de solo lectura del 2 dic 2026, autorizado por la firma, en una empresa con plan
**Sistema POS GastroBar PRO + Premium** (versión 2.8.29). No se abrió ninguna mesa, no se
agregaron productos ni se cerró el turno. Se documenta la estructura, no las pantallas, y cada
punto lleva la mejora de Kaizen (principio de mejora continua: ver `siigo-referencia.md`).

## 1. Estructura de Siigo POS

| Área | Qué tiene |
|---|---|
| Ventas | Pre-cuentas en pestañas (varias abiertas a la vez), buscador por producto, referencia o código, categorías (incluye una de **subrecetas**), favoritos, tipo de comprobante (factura electrónica o documento POS), vendedor, cliente (consumidor final por defecto), guardar pre-cuenta, **dividir cuenta**, cobrar |
| Mesas | Canales: **mesas, domicilios, para llevar y pedidos en barra**; cada mesa con estado (libre/ocupada), valor, mesero, pre-cuenta e impresión; filtros por estado y mesero |
| Comandas | Vista por mesas y pre-cuentas o por comandas; filtros por mesero y **zona de preparación** (cocina, barra) |
| Turnos | Registro de turnos por vendedor con inicio, fin, estado, cerrar turno y descarga a Excel |
| Caja | Ingresos y retiros de efectivo no asociados a ventas (con número de comprobante); abonos y anticipos de clientes |
| Reportes | Ventas e ingresos, auditoría, reporte diario, saldos de inventario, indicadores de ventas |
| Configuración | Categorías, etiquetas, vista de comandas, impresoras y zonas de impresión, módulo administrativo |
| Siigo A la orden | App Android/iOS para pedidos y su configuración |

**Hallazgo en la empresa revisada:** el turno de caja n.º 14 está **abierto desde el 19 sept 2026**
(dos meses y medio). Así no se puede cuadrar la caja por día ni detectar faltantes a tiempo.

## 2. Mejoras Kaizen para el módulo POS

| Siigo POS | Mejora Kaizen |
|---|---|
| Turnos que pueden quedar abiertos indefinidamente | **Turno diario obligatorio**: alerta al pasar 24 horas, **arqueo ciego** (el cajero cuenta sin ver el esperado), diferencia registrada con responsable y aprobación |
| Categoría de "subrecetas" como producto más | La venta descuenta el inventario **por la receta** del módulo de Costos (incluidas las subrecetas), y el informe compara **costo teórico vs. real** por punto de venta, como el informe mensual de Wiki pero diario |
| Canales mesa / domicilio / llevar / barra | El canal es una dimensión de la venta: margen y costo por canal; solo se venden a domicilio las recetas marcadas *domiciliable* |
| Comandas por zona de preparación | Tiempos por comanda (pedido → listo → entregado) para medir la cocina, como la productividad del personal contable |
| Ingresos y retiros de efectivo | Cada retiro exige motivo y soporte; los gastos de caja menor salen ya causados hacia Contabilidad |
| Propina dentro del cobro | La propina voluntaria se registra aparte: no es ingreso del restaurante y se liquida a los empleados |
| POS separado de la contabilidad | Las ventas del POS llegan solas al módulo de Contabilidad (sin exportar e importar) y se cruzan con la DIAN |
| Reportes fijos | Mismos datos en el tablero de la firma: costo de venta %, ticket promedio, ventas por hora y por mesero, comparables entre sedes y empresas |

## 3. Modelo de datos propuesto (módulo POS, se vende solo o con los demás)

- **PuntoVenta**: sede, bodega de descargue, resolución de numeración (documento equivalente POS, DIAN 20, o factura electrónica 01).
- **Zona** y **Mesa**: salón, terraza o barra; capacidad y estado.
- **Turno**: punto de venta, cajero, apertura con base, cierre con arqueo ciego por forma de pago, diferencia y aprobación.
- **Pedido**: canal (mesa, domicilio, llevar, barra), mesa, mesero, cliente, estado; varias pre-cuentas y división de cuenta.
- **LíneaPedido**: receta o producto, modificadores (etiquetas: "sin cebolla", "término medio"), zona de preparación, estado de la comanda y tiempos.
- **Venta**: documento electrónico (POS o factura), totales, impoconsumo 8 %, propina aparte.
- **Pago**: forma de pago (efectivo, tarjeta, transferencia, QR), referencia y propina.
- **MovimientoCaja**: ingresos y retiros con motivo y soporte; **Anticipo** de clientes.

Pendiente de la firma: confirmar si los clientes de restaurante facturan en el POS con documento
equivalente POS o con factura electrónica, y qué datafonos y medios de pago QR usan.
