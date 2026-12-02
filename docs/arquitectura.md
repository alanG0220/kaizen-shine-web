# Arquitectura — Kaizen Causación

## Decisiones (reunión con Mateo, 1 dic 2026)

- React (Netlify) + Django/DRF (Render) + PostgreSQL y Storage (Supabase).
- Inicio de sesión desde la página de Kaizen → `app.kaizengbsas.com`. El login lo maneja Django (JWT),
  con roles y acceso por empresa. Supabase se usa solo como base de datos y almacenamiento, no como Auth,
  para poder migrar a AWS (RDS + S3) sin cambiar código.
- Clientes 50 % SIIGO Nube / 50 % World Office: dos exportadores en el mismo hito, un adaptador por programa.
- Estructura contable al estilo SIIGO Nube.
- Se deja la parametrización para ser Proveedor Tecnológico de la DIAN (fase 6).

## SaaS multitenant (como World Office empresarial, pero en la nube)

Una sola base de datos central operada por Kaizen. Tres niveles:

```
Plataforma Kaizen (superusuarios: operan todo, único acceso al panel /admin)
└── Organización  = inquilino del SaaS (Kaizen hoy; otras firmas contables mañana), con plan y límites
    ├── Usuarios internos (personal de la firma: admin de organización, contador o auxiliar) → con selector de empresas
    ├── Usuarios cliente (personas de una empresa cliente) → fijos en SU empresa, sin selector
    └── Empresas clientes (cada una con su NIT, programa contable y datos propios)
        └── sedes, bodegas, PUC, comprobantes, impuestos, productos activos, documentos, causaciones…
```

Reglas de aislamiento (cubiertas por pruebas automáticas):
- Toda petición de datos lleva el encabezado `X-Empresa`; el backend valida acceso y filtra todo por esa empresa.
  Si la empresa no es del usuario responde 404 (no revela que existe).
- Un usuario solo ve empresas de su organización; un acceso no puede cruzar organizaciones.
- El mismo cliente puede estar en dos organizaciones: son copias separadas (NIT único por organización).
- El CUFE es único **por empresa** y el XML solo se acepta si el NIT receptor es el de la empresa activa.
- Terceros (proveedores) son un directorio global de datos públicos del RUT, pero cada empresa solo ve
  los que tienen documentos o reglas con ella.
- Organización suspendida: no ve nada. Límite de empresas por plan.
- **Selector de empresas solo para el personal de Kaizen.** El usuario cliente queda fijo en su empresa aunque
  pida otra (404), no recibe accesos adicionales, puede cargar y consultar sus documentos y ver el catálogo,
  pero no activa productos, no copia parametrización, no ve productividad ni aparece en ella.
- Siguiente capa antes del piloto: Row Level Security en PostgreSQL (Supabase) como segunda barrera.

## Copiar parametrización entre empresas

Como en World Office: las bases no se mezclan, pero la configuración se copia. `POST /api/parametrizacion/copiar/`
(destino = empresa activa) con `origen` y `partes`: puc, comprobantes, impuestos, formas_pago, sedes, productos, reglas.
- Nunca copia documentos ni movimientos.
- Empareja cuentas por código; no copia el ID de SIIGO/World Office (cada empresa tiene los suyos).
- Las reglas de proveedores llegan como PROPUESTA para que el contador del destino las apruebe.
- **Plantillas:** empresas marcadas `es_plantilla` (no reciben documentos). Kaizen puede publicar plantillas
  (`plantilla_publica`, ej. "Restaurante SIIGO") que cualquier organización puede copiar.
- Solo administradores pueden copiar.

## Catálogo maestro de productos (base del módulo de costos)

App `inventario`. Los productos e insumos (cebolla, tomate, pechuga…) y sus grupos de inventario se crean
una sola vez; cada empresa los **activa**.
- `GrupoInventario`: Proteínas, Frutas y verduras, Abarrotes, Lácteos y huevos, Panadería, Salsas, Congelados,
  Bebidas, Aseo y Empaques (estos dos marcados como no materia prima, igual que en los informes de costo de Wiki).
  Cuentas 1405 / 6140 aprobadas (1 dic 2026). Los grupos actuales son provisionales: se reemplazan por los
  grupos unificados que entregará la firma.
- `ProductoMaestro`: 64 productos iniciales de restaurante con unidad DIAN y **sinónimos** (cómo vienen en las
  facturas) para reconocer los ítems del XML en la fase 3.
- Catálogo global (Kaizen) + productos propios de cada organización.
- `ProductoEmpresa`: activación por empresa con su código en SIIGO/World Office, unidad de compra, factor de
  conversión y cuentas. Desactivar no borra.
- Pantalla "Productos": filtrar por grupo, buscar (también por sinónimo), activar uno a uno o el grupo completo.
  Solo contador o administrador.

## Equivalencias con SIIGO Nube

SIIGO Nube organiza todo por empresa y referencia sus catálogos por ID (API `api.siigo.com/v1`).
Nuestros maestros guardan el código visible y el `id_externo` de SIIGO (o World Office) para que el
exportador no tenga que adivinar.

| SIIGO Nube (API) | Nuestro modelo | Notas |
|---|---|---|
| Empresa (una por credencial API) | `empresas.Empresa` | `programa_contable` = SIIGO o WO |
| `document-types` (FC, NC, ND, DS, CC) | `empresas.TipoComprobante` | Varios por clase; replica `cost_center`, `cost_center_mandatory`, `cost_center_default`, `automatic_number` |
| `cost-centers` | `empresas.Sede` (`centro_costo`, `id_externo`) | |
| `warehouses` | `empresas.Bodega` | |
| Plan de cuentas | `empresas.CuentaPUC` | Por empresa; solo cuentas de movimiento |
| `taxes` (IVA, INC, retenciones) | `empresas.Impuesto` | Nombre, % y cuenta en el programa. La tarifa legal y base mínima en UVT viven en la tabla de tarifas por año (hito 2) |
| `payment-types` | `empresas.FormaPago` | Crédito (CxP) o contado |
| `customers` (proveedores) | `terceros.Tercero` + `terceros.ReglaTercero` | Tercero global; regla y cuenta por empresa |
| `purchases` / `journals` | `documentos.Documento` + causación (hito 3) | El exportador SIIGO genera Excel de importación o llama la API |

Pendiente para el hito 2: cargar estos catálogos desde la API de SIIGO (`GET document-types?type=FC`,
`cost-centers`, `taxes`, `warehouses`, `payment-types`) o desde Excel, para no digitarlos.
Las credenciales de la API de SIIGO (usuario + access key + Partner-Id) no se guardan en la base:
se definirá un gestor de secretos antes de activarla.

## Flujo de documentos

Importado → Propuesto → Revisado → Aprobado → Exportado.
Pendiente (con motivo: falta XML, falta regla, valor distinto) desde Propuesto o Revisado.

## Lector de XML (hito 1, ya iniciado)

- `documentos/lector_ubl.py`: AttachedDocument con Invoice en CDATA, o Invoice/CreditNote/DebitNote directos.
  Extrae CUFE, prefijo/número, proveedor (NIT, DV, responsabilidades, municipio), líneas, IVA (01),
  INC (04), retenciones informadas y totales. No resuelve entidades externas (protección XXE).
- `documentos/importador.py`: ZIP (incluye ZIP dentro de ZIP), listado DIAN mapeado por nombre de columna,
  solo grupo "Recibido", idempotente por CUFE, XML original guardado sin modificar, Pendiente si falta XML.
- Falta validar las rutas con XML reales de varios proveedores tecnológicos (Ahí te dejo Madrid).

## Proveedor Tecnológico (fase 6) — parametrización

App `facturacion_electronica`:
- `ProveedorTecnologico`: datos de Kaizen como PT, ambiente, Software ID, vencimiento del certificado.
- `ConfiguracionEmisor`: cada cliente que facture por Kaizen (set de pruebas, TestSetId, RADIAN).
- `ResolucionNumeracion`: rangos autorizados por tipo de documento (factura, NC, ND, documento soporte,
  POS electrónico, nómina).
- `RequisitoHabilitacion`: lista precargada de requisitos de la Resolución 000165 de 2023, art. 55
  (patrimonio 20.000 UVT, ISO 27001, plan de contingencia, infraestructura, ANS, PQRSF, personal, etc.).

PIN del software, certificado de firma, su clave y la clave técnica **nunca** van en la base:
solo se guarda el nombre del secreto donde viven.

## Seguridad (preparación ISO 27001)

- Auditoría de cambios en todos los maestros y documentos (`django-simple-history`).
- Acceso por empresa asignada; tokens de 30 minutos.
- HTTPS obligatorio, HSTS y cookies seguras en producción.
- Pendiente antes del piloto: segundo factor, copias de respaldo con prueba de restauración (Supabase Pro),
  política de tratamiento de datos (Ley 1581).

## Rastreo de actividad y productividad del personal

App `actividad`:
- **SesionTrabajo**: se abre al iniciar sesión y se cierra al salir, al iniciar otra sesión o tras 5 minutos sin latidos.
  El navegador envía un latido por minuto. Cada latido suma hasta 90 s a **tiempo conectado** y, si la pestaña
  está visible y hubo mouse/teclado/scroll en los últimos 2 minutos, también a **tiempo activo**.
  Guarda IP y navegador.
- **Evento**: entrar, salir, cargar (con cantidad), ver/revisar documento (con duración medida en el navegador),
  corregir, marcar revisado, aprobar, pendiente, exportar, regla. Las acciones de los hitos 3 a 6 se
  registran con `actividad.models.registrar(...)` en cada punto donde ocurren.
- Los registros son de solo lectura en el admin: no se crean, editan ni borran a mano.
- **Reporte** `GET /api/actividad/productividad/?desde=&hasta=` y pantalla "Productividad": por usuario, días,
  horas conectado, horas activo, % activo, documentos cargados, trabajados y aprobados, documentos por hora activa
  y tiempo promedio por documento contra la meta de 1,5 minutos.
- **Quién ve qué:** administrador ve a todos; contador ve a los usuarios de sus empresas; auxiliar solo a sí mismo.
- **Aviso legal:** antes de usarlo para evaluar al personal, informar a los trabajadores por escrito que su
  actividad en el sistema se registra y con qué fin (política de tratamiento de datos, Ley 1581, y reglamento interno).

## Decisiones del 2 dic 2026 (referencia: Cifrato, Payana, N1)

### 1. Entrada principal: sincronización con el token de la DIAN
La firma ya lo trabajó y rinde más que descargar y subir. El ZIP y el Excel quedan como respaldo.
- `documentos/dian/cliente.py`: interfaz `ClienteDIAN` (listar recibidos por rango, descargar XML por CUFE).
  **Pendiente Mateo:** implementar `ClienteDIANPortal` con el método que la firma ya usa.
- El token se pega en cada sincronización, vive solo en memoria (hilo del mismo proceso, no pasa por colas
  ni base de datos), nunca se registra y se borra de los mensajes de error (`***`). Hay prueba automática de esto.
- `SincronizacionDIAN` guarda rango, avance y resultado (sin token). Una a la vez por empresa; máximo 3 meses.
- Usa el mismo flujo del importador: idempotente por CUFE, NIT receptor validado, Pendiente "Falta XML".
- Pausa configurable entre descargas (`DIAN_PAUSA_SEG`) para no saturar la DIAN.

### 2. Aprendizaje automático (como Payana)
`terceros/aprendizaje.py`. Cada aprobación o corrección del contador enseña al sistema:
- **Por proveedor:** N aprobaciones seguidas sin corrección (3 por defecto, configurable por empresa) vuelven la
  regla APROBADA y AUTOMÁTICA. Una corrección cambia la cuenta y reinicia la racha. El contador puede bloquear
  la automatización de un proveedor.
- **Por ítem:** reconoce productos del catálogo por sus sinónimos y aprende la cuenta de cada producto en la
  empresa, para proveedores nuevos.
- **La próxima factura:** regla automática → sale causada sola; según la empresa queda aprobada directamente
  (`aprobacion_automatica`) o lista para aprobar en lote con un clic. Confianza 0–1 en cada sugerencia.
- Impuestos y retenciones nunca se aprenden: se calculan con la tabla de tarifas.
- Se conecta al motor de causación en el hito 3 (`sugerir` antes de proponer, `aprender` al aprobar).

### 3. Cruce de facturas DIAN contra compras de InTuPOS
Primera implementación, mientras el POS propio sale al aire. Usa el Reporte 638 (encabezados de compra)
ya validado con Wiki. Diferencia frente a Cifrato/Payana/N1.

### 4. Eventos RADIAN dentro del programa
`facturacion_electronica/radian.py` y `EventoRADIAN`. Envío en lote de acuse (030), recibo del bien/servicio (032),
aceptación expresa (033) o reclamo (031, con motivo). Valida: solo facturas a crédito (forma de pago 2 del XML),
orden obligatorio, sin repetir, reclamo y aceptación excluyentes. Solo contador o administrador.
El envío firmado lo hace el software de facturación de la empresa (Kaizen como PT o un PT contratado):
**pendiente Mateo** implementar el `Enviador` real; si falla queda Rechazado y se puede reintentar.
API: `POST /api/radian/lote/` con `documentos` y `ciclo_completo` o `tipos`.


## Tablas de tarifas tributarias (app `tributario`)

Las tarifas no van por año sino por **vigencia** (desde/hasta) con la **norma** que las soporta, porque cambian a mitad de año
(en 2026: Decreto 0572, su suspensión el 8 de mayo y su restablecimiento el 1 de julio; ICA de Bogotá con el Acuerdo 1084).
- `TablaTarifas` nacional: UVT, ReteIVA y conceptos de retención (base mínima en UVT, tarifa declarante y no declarante).
- `TablaTarifas` municipal: tarifas ICA por actividad (CIIU o código municipal), tarifas residuales y bases mínimas de ReteICA.
- Estados: **Borrador** (no se usa) y **Validada** (en uso, con quién y cuándo la validó). No se pueden cruzar dos validadas.
- **Nueva versión**: copia una tabla completa como borrador para el siguiente cambio; al validarla, la anterior se cierra sola el día antes.
- Cada factura se calcula con la tabla vigente en **su** fecha.
- `calcular_retenciones()` devuelve cada retención con base, tarifa, valor, norma y el **motivo** (por qué aplica o no):
  agente de retención, autorretenedor (O-15), régimen simple (O-47), gran contribuyente (O-13, sin ReteIVA), base mínima,
  declarante o no, agente de ReteICA en el municipio y tarifa por actividad o residual.
- Carga inicial 2026 en **borrador** (UVT $52.374; Decreto 0572 y su suspensión; ICA Bogotá restaurantes 13,8 por mil).
  Carlos debe verificarla contra la norma y validarla en el administrador antes del piloto.


## Proveedores completos y retenciones según ambas partes

- El proveedor se crea desde el XML con NIT, DV, nombre, **tipo de persona** (`cbc:AdditionalAccountID`), **responsabilidades DIAN**
  (`cbc:TaxLevelCode`), **CIIU** (`cbc:IndustryClassificationCode`) y municipio. Las personas jurídicas quedan como declarantes.
  Facturas posteriores **completan** los campos vacíos sin pisar lo que el contador corrigió.
- `Tercero.faltantes` / `ficha_completa`: la carga y el cálculo avisan qué le falta a la ficha (DV, responsabilidades, CIIU, municipio,
  tipo de persona, declarante).
- Las retenciones cruzan la **condición de la empresa cliente** (agente de retención, régimen simple, agente de ReteIVA,
  gran contribuyente, agente de ReteICA por municipio) con las **responsabilidades del proveedor** (O-13, O-15, O-47) y su actividad (CIIU → tarifa ICA).

## Excel (importar y exportar)

En el administrador, botones **Importar** y **Exportar** (XLSX o CSV) en: empresas, PUC, sedes, bodegas, comprobantes, impuestos,
terceros, catálogo de productos y grupos, productos por empresa, tablas de tarifas, conceptos de retención, tarifas ICA y municipios.
Solo exportar: documentos, reglas aprendidas y solicitudes de contacto. Cada importación muestra una vista previa y, si una fila
falla, no se importa nada. Las tablas de tarifas importadas entran siempre en borrador.
