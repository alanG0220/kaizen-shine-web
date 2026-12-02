# SIIGO Nube como referencia funcional — y cómo lo mejora Kaizen

Recorrido de solo lectura hecho el 2 dic 2026 en una empresa con plan **Siigo Advanced** (contabilidad, nómina e inventario),
con autorización de la firma. No se creó, modificó, guardó ni ejecutó nada. No se copian pantallas ni textos de SIIGO:
se documenta la **estructura de datos** para que lo que Kaizen produce encaje con SIIGO al exportar, y se propone una
**mejora** en cada punto.

> **Principio Kaizen (mejora continua):** nada se toma "tal cual". Cada estructura que se adopta debe resolver un problema
> que SIIGO deja abierto, y el sistema queda preparado para seguir cambiando (tablas por vigencia, catálogos editables,
> importación/exportación en Excel, historial de cambios, pruebas automáticas que protegen cada mejora).

---

## 1. Mapa de configuración de SIIGO Nube

| Área | Opciones |
|---|---|
| General | Perfil de la organización, logo, contrato, usuarios y permisos, invitar contador, bloqueo de fecha de transacciones, ciudades |
| Habilitaciones DIAN | Facturación electrónica, sincronizar resolución, nómina electrónica, documento soporte (y su resolución), seguimiento del certificado digital |
| Ventas | Tipos de factura de venta/ingreso, cotizaciones, remisiones, notas débito, recibos de caja, notas crédito; renovación de numeración; seguimiento de cobranza; importación; formatos de impresión |
| Compras y gastos | Tipos de compra/gasto, órdenes de compra, documento soporte, nota de ajuste a documento soporte, recibo de pago/egreso; formatos |
| Clientes y proveedores | Campos libres, desbloqueo de correos, importación (terceros, saldos iniciales CxC y CxP), recaudo |
| Productos y servicios | Categorías, listas de precios, bodegas, unidades de medida FE, configuración de inventarios, notas de ensamble, importación (productos, ajustes, saldos iniciales, conteo físico) |
| Nómina | Cargos, configuración, conceptos, parámetros contables, prefijos; importación (empleados, contratos, acumulados, salarios) |
| Contabilidad | Impuestos (y autorretenciones), centros de costo, cuentas contables, gastos/costos frecuentes, otros ingresos, formas de pago, comprobantes contables, grupos de activos; importación (comprobantes, activos, saldos iniciales) |

En la página de inicio SIIGO ya ofrece **"Causación automática DIAN"** e **"Importa una compra o gasto desde XML o ZIP"**:
confirma que la causación por empresa ya no es diferencial; el valor de Kaizen está en lo multi-cliente (ver `arquitectura.md`).

---

## 2. Estructuras y mejoras

### 2.1 Impuestos (Contabilidad → Impuestos)

**SIIGO:** cada impuesto tiene código, nombre, tipo, tarifa (o "por valor") y **cuatro cuentas**: ventas, compras,
devolución en ventas y devolución en compras. Tipos: IVA, Retefuente, ReteICA, ReteIVA, Impoconsumo, Bebidas azucaradas,
Comestibles ultraprocesados y Ad-Valorem. Pestaña aparte de autorretenciones.

**Debilidades observadas:** el impuesto se define solo por la **tarifa**; no dice a qué concepto legal corresponde ni desde
cuándo rige, así que un cambio de norma obliga a crear impuestos nuevos a mano. En la empresa revisada hay impuestos cuyas cuentas
no corresponden a su tarifa (p. ej. un IVA 0 % apuntando a cuentas del 19 %, un ReteICA de una tarifa con cuenta de otra).

**Kaizen:**
- Separar **lo legal** (tabla de tarifas por vigencia: concepto, base mínima, tarifa declarante/no declarante, norma — ya hecho en `tributario`)
  de **lo contable** (las 4 cuentas de cada impuesto en la empresa).
- `empresas.Impuesto` pasa a tener las **4 cuentas** (ventas, compras, devolución ventas, devolución compras), el indicador "por valor"
  y los tipos nuevos (bebidas azucaradas, ultraprocesados, ad-valorem).
- **Validador de parametrización:** alerta cuando la cuenta de un impuesto no corresponde a su tipo o tarifa (auditoría automática
  que hoy hace el contador a ojo).

### 2.2 Centros de costo (Contabilidad → Centro de costos)

**SIIGO:** dos niveles: **centro** (código de 2 dígitos) y **subcentro** (código del centro + 2 dígitos, ej. 01 → 0101);
cada centro nace con su primer subcentro. Se pueden restringir por comprobante ("definir comprobantes").

**Kaizen:** hoy `Sede` es un solo nivel. Se agrega **subcentro** (Sede → Subcentro) con el mismo código para exportar sin
reprocesos, y se mejora: el subcentro se puede ligar a una **bodega** y a un **punto de venta de InTuPOS**, para que costos y
contabilidad usen la misma llave (hoy se cruzan a mano).

### 2.3 Tipos de comprobante (Contabilidad, Compras, Ventas)

**SIIGO:** cada tipo tiene código numérico, nombre interno y título visible. Comprobantes contables (ajustes, depreciación,
costeo, diferidos, nómina 992–997, cierre 998, saldos iniciales 999, etc.) y tipos de compra/gasto (factura de compra,
documentos soporte por sede, ingresos por nacionalización o consignación).
La configuración de un tipo de **compra** incluye: numeración (próximo número, automática), habilitar centros de costo,
decimales, AIU, otros impuestos cargo, cuenta para descuentos por ítem, **habilitar ReteIVA y ReteICA**, formato de impresión
y columnas visibles.

**Kaizen:** `TipoComprobante` agrega: AIU, otros impuestos cargo, decimales, cuenta de descuentos, **ReteIVA/ReteICA habilitados
por tipo**. Mejora: el motor solo propone ReteIVA/ReteICA si el tipo lo permite **y** la tabla de tarifas lo exige, y avisa si
hay contradicción (p. ej. empresa agente de ReteICA con el tipo de compra sin ReteICA habilitado).

### 2.4 Terceros (Crear tercero)

**SIIGO:** un tercero puede ser **cliente, proveedor y/u otro** (fondos, bancos) a la vez; tipo de persona; tipo y número de
identificación con DV; **autocompletar datos** desde el NIT; nombres y apellidos o razón social, nombre comercial; contacto de
facturación; responsabilidades fiscales: **O-13, O-15, O-23, O-47, R-99-PN** (mínimo R-99-PN).

**Kaizen:** `Tercero` agrega roles (cliente/proveedor/otro), tipo de identificación, nombres/apellidos y nombre comercial,
y contacto. Mejoras ya hechas o en curso:
- Se crea **completo desde el XML** (CIIU, responsabilidades, tipo de persona, municipio) y se completa con cada factura.
- **Ficha incompleta** marcada con lo que falta, porque de eso dependen las retenciones.
- Un tercero es **global** (un solo registro por NIT) y su regla contable es **por empresa**; SIIGO lo duplica en cada empresa.

### 2.5 Productos y categorías (Productos y servicios)

**SIIGO:** la categoría define **cuatro cuentas**: inventario, costo de ventas, ingreso y devoluciones; y si es producto o servicio
(las de servicio no usan inventario ni costo). Además: listas de precios, bodegas, unidades de medida de FE, configuración de
inventarios, notas de ensamble, ajustes y conteo físico.

**Debilidad observada:** categorías de **servicios** (transporte, alojamiento, comisión, domicilio, arriendo) creadas como
"producto", con cuenta de inventario y de costo; distorsiona inventario y costo de ventas.

**Kaizen:** `GrupoInventario` pasa de 2 cuentas sugeridas a las **4 de SIIGO** y el tipo producto/servicio; un grupo de servicio
**no acepta** cuenta de inventario (validación). Las **notas de ensamble** de SIIGO son la base para las **recetas** del módulo de
costos (fase 3): Kaizen las mejora con rendimiento, merma y costo teórico vs. real por punto de venta.

### 2.6 Nómina (Conceptos de nómina)

**SIIGO:** cada concepto tiene código, descripción, tipo (ingreso/deducción), **grupo electrónico** (el grupo de la nómina
electrónica DIAN: cesantías, transporte, horas extras, etc.), **factor** (ej. 1,25 hora extra diurna; 2,25 dominical nocturna),
**bases del empleado** que afecta (salud, pensión y FSP, retención, cesantías, prima, vacaciones) y **bases de la empresa**
(salud y pensión empresa, parafiscales, ARL, provisiones), y estado. Además: cargos, prefijos y parámetros contables.

**Kaizen (fase nómina):** misma estructura, con **factores y porcentajes en tablas por vigencia** (como las tarifas: cambian por
ley, p. ej. la reducción de jornada y los recargos) en lugar de valores fijos en cada concepto, y validación de que cada concepto
tenga grupo electrónico antes de transmitir.

### 2.7 Formatos y numeración

**SIIGO:** cada documento tiene formato de impresión (básico 1–3) y columnas visibles; la numeración y su vencimiento se
vigilan con procesos de "renovación" y "habilitación".

**Kaizen:** se deja para la fase de facturación propia. Ya existe `ResolucionNumeracion` con rango, vigencia y disponibles
(`facturacion_electronica`); mejora: alerta automática por correo (Resend) cuando la numeración esté por agotarse o vencerse.

---

## 3. Cambios al modelo que salen de este recorrido

| # | Cambio | Dónde | Prioridad |
|---|---|---|---|
| 1 | Impuesto con 4 cuentas, "por valor" y tipos nuevos | `empresas.Impuesto` | Alta (exportador SIIGO) |
| 2 | Subcentros de costo ligados a bodega y punto de venta | `empresas.Sede` → `Subcentro` | Alta |
| 3 | Tipo de comprobante con ReteIVA/ReteICA habilitados, AIU, decimales, cuenta de descuentos | `empresas.TipoComprobante` | Alta |
| 4 | Tercero con roles, tipo de identificación, nombres/apellidos, nombre comercial, contacto | `terceros.Tercero` | Media |
| 5 | Grupo de inventario con 4 cuentas y tipo producto/servicio | `inventario.GrupoInventario` | Media |
| 6 | Validador de parametrización (cuentas vs. tipo/tarifa, servicios con inventario, contradicciones de retención) | nuevo | Media — diferencial Kaizen |
| 7 | Conceptos de nómina con grupo electrónico, factor por vigencia y bases | fase nómina | Baja (fase posterior) |

Todo cambio entra con migración, prueba automática e importación/exportación en Excel, y queda en el historial de cambios.
