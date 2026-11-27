# Mejoras de venta — Mercadito P&P

Pedido de Nek (2026-11-25): «¿qué más mejoras puedes hacer ahora?» → eligió **las tres, en ese orden**.

## T1 · Anular venta + historial del día
- [x] S1 Migración: columnas `anulada` y `anulada_en` en `ventas` (idempotente, sin perder datos).
- [x] S2 `POST /api/ventas/{id}/anular`: devuelve stock de cada línea, deja movimiento con motivo `anulacion`, marca la venta. Doble anulación → 409.
- [x] S3 Excluir ventas anuladas de `resumen` (4 consultas), `ranking/ventas` y totales; `GET /api/ventas` expone `anulada`.
- [x] S4 Pruebas: anular devuelve stock, la venta sale de los totales, no se anula dos veces, 404 si no existe.
- [x] S5 Interfaz: bloque «Ventas de hoy» en Informes con hora, monto, pago y botón Anular (confirmación), y las anuladas tachadas.

## T2 · Cierre de caja por forma de pago
- [x] S1 Tabla `cierres` (fecha, efectivo, debito, transferencia, total, contado, diferencia, usuario) + migración.
- [x] S2 `GET /api/cierre` (hoy o fecha) devuelve los totales por forma de pago y el cierre si ya existe.
- [x] S3 `POST /api/cierre` guarda el conteo de caja y la diferencia; repetir el día actualiza el cierre.
- [x] S4 Pruebas: totales por pago, diferencia correcta, actualizar el mismo día no duplica.
- [x] S5 Interfaz: tarjeta «Cierre de caja» en Informes con efectivo/débito/total, campo «conté en la caja» y diferencia en verde o rojo.

## T3 · Lector de código de barras
- [x] S1 Campo «Escanea el código» en Vender: Enter busca por código exacto y agrega 1 al ticket.
- [x] S2 Si el código no existe, aviso claro; si existe, limpia el campo y devuelve el foco (el lector encadena).
- [x] S3 Verificación en navegador a 324×595 y 393×820.

## Verificación
- `pytest server/tests -q` (20 pruebas actuales + las nuevas).
- Medición sobre la URL pública en el tamaño real del teléfono de Nek (324×595).

## Log

- 2026-11-25 · T1: `POST /api/ventas/{id}/anular` con `anulada`/`anulada_en`; resumen y ranking filtrados por `anulada = 0`. Medido: total $62.950 -> $55.550 y boletas 9 -> 8 al anular una de $7.400; el stock vuelve a la bodega.
- 2026-11-25 · T2: tabla `cierres` y `GET/POST /api/cierre` con `ON CONFLICT(fecha)`; la diferencia se mide contra el efectivo, porque el débito no está en la caja. Verificado: conté $38.050 con $37.050 vendidos -> «Sobran $1.000».
- 2026-11-25 · T3: campo `#codigo-barras` en Vender; Enter agrega y devuelve el foco. Faltaba declarar su `grid-area` en `#vista-vender`: sin eso el navegador lo empujaba al final de la página (medido en y=3040).
- 2026-11-25 · 24 pruebas en verde. Túnel: Cloudflare devolvió 429 en los rápidos; `demo.sh` cae ahora al túnel SSH de localhost.run y vacía los logs antes de arrancar (el QR quedaba apuntando a un dominio muerto).
