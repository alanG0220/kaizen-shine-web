# Integración con plataformas de domicilios (Rappi, DiDi Food, agregadores)

Estado: **base lista, conectores pendientes**. El POS ya sabe recibir, enviar a cocina y facturar
órdenes de cualquier plataforma. Falta conectar cada plataforma cuando entregue credenciales.

## Cómo funciona
1. Cada punto de venta registra sus plataformas en el admin (inline «Integraciones de domicilios»):
   plataforma, ID de la tienda, **nombre** del secreto con las credenciales (variable de entorno en
   Render; nunca la llave) y la forma de pago de la cuenta por cobrar a la plataforma (ej. 130505xx).
2. El cajero pulsa «⬇ Órdenes de Rappi» (o el proceso automático llama `pos.plataformas.sincronizar`).
3. El conector de la plataforma devuelve las órdenes nuevas como `OrdenExterna` y `recibir_orden`:
   - crea la cuenta como domicilio **de tercero** (sin propina ni recargo: los cobra la plataforma);
   - cruza cada SKU con el **código del ítem de la carta** (ej. CM056); si alguno no cruza, la orden
     se rechaza con el SKU faltante para corregir la carta;
   - cruza las selecciones por nombre (las que no cruzan quedan en observaciones);
   - factura el **precio que pagó el cliente en la app**;
   - envía las comandas a cocina;
   - si la orden ya se pagó en la app, la cierra con la resolución DIAN contra la cuenta por cobrar a
     la plataforma; si no, queda abierta para cobrarla en caja;
   - nunca registra dos veces la misma orden (restricción única plataforma + n.º de orden).
4. A cada orden se le confirma a la plataforma si se aceptó o se rechazó.

## Para conectar una plataforma
Crear una clase que herede de `pos.plataformas.Conector` e implemente:
- `ordenes_nuevas()` → lista de `OrdenExterna` (traducir el JSON de la plataforma);
- `confirmar(orden_id, aceptada, motivo)` → aceptar o rechazar en la plataforma.

Registrarla en `settings.POS_CONECTORES_DOMICILIO`, por ejemplo
`{"RAP": "pos.conectores.rappi.ConectorRappi"}`. Las credenciales se leen del entorno con
`os.environ[integracion.secreto_credenciales]`.

## Lo que exige cada plataforma (verificar al momento de conectar)
- **Rappi:** Rappi Partners API; acceso de producción con certificación del equipo de integraciones
  de Rappi, mínimo 45 s entre consultas y 98 % de éxito. Los productos se asocian por SKU.
  Documentación: https://dev-portal.rappi.com/en/api-reference/
- **DiDi Food:** usualmente a través de agregadores (Deliverect, Ordatic…). Exige aceptar cada
  orden en máximo 5 minutos o la cancela y puede desconectar la tienda: la sincronización debe ser
  automática y frecuente, no solo manual.
- **Agregador:** una sola conexión para varias plataformas (plataforma «Agregador»).

## Pendiente
- Conectores reales y recepción por webhook (con verificación de firma) además de la descarga.
- Liquidación de la plataforma: comisiones y retenciones que descuenta al pagar al restaurante.
- Sincronizar la carta (precios y disponibilidad) hacia las plataformas.
