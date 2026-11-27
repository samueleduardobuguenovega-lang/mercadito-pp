# Mercadito P&P v3 — mejoras desde el feedback del cliente

Sexta visita al local (Mercadito P&P, Ovalle). El dueño usó la app en su mostrador y dejó
seis observaciones textuales. Esta entrega las convierte en funciones, sin romper el flujo
de caja que ya usa el vendedor.

## Feedback del cliente (verbatim)

1. "Ranking de ventas"
2. "Pasar la información de excel al proyecto"
3. "Tener siempre un respaldo en caso de problemas"
4. "Aviso de stock crítico"
5. "Resumenes de todo diferentes fechas"
6. "Ranking de inventario, catalogado en distintas tablas de fácil modificación"

## Specs

- S1 (1) Ranking de ventas por producto en un rango de fechas: unidades, monto y % del total.
- S2 (2) Importar un archivo .xlsx tal cual lo edita el dueño, con vista previa antes de aplicar.
- S3 (3) Respaldo automático de la base (al arrancar y antes de cada importación o restauración),
  descarga del respaldo desde la app y restauración con paso de confirmación.
- S4 (4) Aviso de stock crítico con umbral por producto (`stock_minimo`), visible al entrar y en
  la lista de productos.
- S5 (5) Resúmenes por rango: hoy, ayer, 7 días, este mes o fechas elegidas; totales, ticket
  promedio, ventas por día y por forma de pago.
- S6 (6) Ranking de inventario (valorizado y por unidades) en tabla editable en línea: precio,
  stock, mínimo y categoría se corrigen ahí mismo, sin abrir el editor de producto.
- S7 (no romper) El flujo de vender, la sesión por PIN, los atajos de tamaño de letra y las
  pruebas existentes siguen igual.

## Tasks

- T1 (S7) Línea base: tests actuales en verde antes de tocar nada — 8 pruebas.
- T2 (S4,S6) Migración de esquema idempotente: `productos.categoria`, `productos.stock_minimo`.
- T3 (S3) Módulo de respaldos: crear, listar, descargar, restaurar, retención de 40 copias.
- T4 (S1,S5) Endpoints de informes: `/api/resumen` con rango, `/api/ranking/ventas`.
- T5 (S6) `/api/inventario` valorizado + `PATCH /api/productos/{id}` para edición en línea.
- T6 (S2) `/api/importar/archivo` multipart: .xlsx (openpyxl) o CSV; núcleo compartido con el
  importador de texto que ya existía.
- T7 (S6) Exportar inventario a .xlsx para editar en Excel y volver a importar.
- T8 (S1..S6) Frontend: aviso de stock, pantalla INFORMES con rango, ranking de ventas,
  tabla de inventario editable, bloque de respaldos.
- T9 (S7) Pruebas nuevas + suite completa; verificación con capturas reales.
- T10 (S7) Despliegue en contenedor y verificación por HTTP.

## Log

- L1 (2026-11-10) Arranque. El repo vive en pctesla y la app no está corriendo: el contenedor
  anterior quedó en el minipc, que hoy está apagado como respaldo frío. Se trabaja sobre copia
  local, se prueba con la suite y se despliega en pctesla :8090.

## Verification

```
cd /opt/data/work/mercadito-pp
/opt/data/work/venv-test/bin/python -m pytest server/tests -q
```
