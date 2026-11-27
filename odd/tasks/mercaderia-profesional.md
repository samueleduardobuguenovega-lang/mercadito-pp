# Mercadería profesional — costo, proveedores, recepción y kardex

Objetivo: alinear el control de mercadería de Mercadito P&P con lo que hacen los
sistemas profesionales (Shopify, Square, Odoo) en vez de iterar con el cliente.
Pedido de Nek (2026-11-27): «¿cuál es el plan para integrarlo a mi proyecto?» →
eligió avanzar **de a un slice por vez**. Ruta: inline (una pieza, acoplada).

Dato de partida: `server/app.py` ya tenía kardex (`movimientos`), descuento de stock
al vender, anulación, cierre de caja, respaldos e importación de planillas. Faltaba
lo que hace auditable el inventario: costo, documento, proveedor y recepción por lote.

## T1 · Costo y valorización  [COMPLETO 2026-11-27]
- [x] S1 Migración idempotente: `productos` + `precio_compra`, `unidad`, `descripcion`;
      `movimientos` + `costo_unitario`, `documento`.
- [x] S2 API: costo, unidad y descripción en alta, edición completa y edición rápida
      de la tabla; cada movimiento nuevo guarda el costo con que se movió.
- [x] S3 `/api/inventario` valoriza **al costo** (`precio_compra × stock`), y agrega
      `valor_venta`, `margen`, `margen_unidad`, `margen_pct`, `total_costo`,
      `total_venta`, `total_margen` y `sin_costo`. Sin costo cargado el margen es
      desconocido (`null`), no "todo ganancia".
- [x] S4 Importación y exportación de planillas entienden la columna `costo`; una
      planilla sin costo no borra el costo que ya tenía el producto.
- [x] S5 Interfaz: la tabla de Informes suma columnas Costo y Margen editables, la
      línea de totales muestra mercadería al costo, margen y cuántos productos
      faltan de costo; el alta de producto pide costo y unidad de venta; la lista de
      Productos muestra "+margen · costo" bajo el nombre. En la pantalla de venta el
      cajero **no** ve el costo.
- [x] S6 Pruebas: `server/tests/test_costo.py` (12 casos) + ajuste de las dos pruebas
      cuyo resultado cambió a propósito. Suite completa: 36 pasan.
- [x] S7 Verificación en vivo: migración sobre copia de la base real (31 productos,
      $807.400 de valor de venta), alta de producto con costo por pantalla, edición
      de costo en la tabla con totales al día, venta que descuenta al costo.

## T2 · Proveedores  [COMPLETO 2026-11-27]
- [x] S1 Tabla `proveedores` (nombre, RUT, contacto, teléfono, dirección, plazo de pago,
      plazo de entrega, notas, activo) creada también en bases existentes al arrancar.
- [x] S2 `productos.proveedor_id` y `productos.sku_proveedor`.
- [x] S3 API `/api/proveedores` (listar con búsqueda por nombre/RUT/contacto, crear,
      editar, borrar) y `/api/proveedores/{id}/productos`. Un proveedor con productos
      no se borra: se da de baja y los productos conservan de dónde vinieron.
- [x] S4 Pantalla Proveedores en la portada (tarjeta propia): lista con plazos y valor
      al costo, alta y edición en ventana, buscador con pausa. El editor de producto
      elige proveedor y guarda su código de factura (SKU).
- [x] S5 Pruebas: `server/tests/test_proveedores.py` (11 casos). Suite: 47 pasan.
- [x] S6 Verificación en vivo sobre copia de la base real: alta, edición, asociación de
      un producto, baja con producto asociado y reapertura mostrando "(dado de baja)".

## T3 · Recepción de mercadería por lote  [COMPLETO 2026-11-27]
- [x] S1 Tablas `recepciones` (proveedor, documento, fecha, unidades, total costo,
      notas, usuario) y `recepcion_lineas` (producto, cantidad, costo unitario,
      costo anterior, costo nuevo) + migración idempotente.
- [x] S2 `POST /api/recepciones`: un solo guardado genera N movimientos con motivo
      `compra`, su costo y el documento; actualiza `precio_compra` por promedio
      ponderado y deja `costo_anterior`/`costo_nuevo` en la línea.
- [x] S3 Interfaz: pestaña *Recibir* con carro; escanear o buscar → cantidad → costo →
      agregar; varias líneas del mismo documento y guardado único. El mismo producto
      repetido en el carro se fusiona con costo ponderado.
- [x] S4 Guardia de documento repetido: el mismo documento del mismo proveedor se
      rechaza (409) y la pantalla avisa; no se cuenta dos veces la misma factura.
- [x] S5 Pruebas: `server/tests/test_recepciones.py`, 100+50 unidades en un guardado,
      costo 2.000 → 2.500, kardex con el documento, stock resultante.
- [x] S6 Verificación en vivo en celular (390×844): recepción F-8891 (100 @ 2.500 y
      50 @ 2.500), toast de duplicado, kardex con costo anterior/nuevo.

## T4 · Motivos de catálogo y conteo cíclico  [COMPLETO 2026-11-27]
- [x] S1 `MOTIVOS` en `server/app.py`: compra, devolucion, anulacion, alta, importacion
      (+1); venta, merma, robo (−1); ajuste, conteo (±). `POST /api/movimientos`
      valida motivo, signo y stock no negativo. `GET /api/motivos` lo publica.
- [x] S2 `POST /api/conteos`: guarda sistema/contado/diferencia por línea, genera un
      movimiento `conteo` por diferencia, valoriza (`valor_diferencia`) y registra quién.
- [x] S3 Kardex con filtros por producto, motivo y fechas (`GET /api/movimientos`) y
      ventana de kardex por producto desde el editor.
- [x] S4 Interfaz: pestaña *Contar* con buscador, delta "faltan N / sobran N / igual",
      resumen de contados y diferencia valorizada.
- [x] S5 Pruebas: `server/tests/test_conteos.py` — motivo inválido, signo inválido,
      conteo que ajusta, kardex que filtra, y guardia de que todo movimiento use el
      catálogo (motivo suelto rompe el informe).

## T5 · Punto de reorden y alertas  [COMPLETO 2026-11-27]
- [x] S1 Cálculo: venta diaria (30 días) × plazo de entrega del proveedor + stock mínimo;
      objetivo = venta diaria × (plazo + 15) + mínimo; `pedir` = objetivo − stock.
- [x] S2 `GET /api/reponer` con `rop`, `pedir`, `dias`, `urgente`, `costo_reposicion`,
      proveedor y resumen (`urgentes`, `costo_total`). Pantalla *Reponer* dentro de
      Mercadería, con etiquetas "pedir ya" / "pronto".
- [x] S3 Pruebas: `server/tests/test_reponer.py` — reorden esperado con ventas y plazo
      conocidos, urgente bajo reorden, sin proveedor, producto sin ventas, cuánto pedir.

## T6 · Dashboard del dueño y entrega académica  [COMPLETO 2026-11-27]
- [x] S1 Informes por Hoy / Ayer / 7 días / Este mes / **Este año** / Todo, con vendido,
      boletas, ticket promedio y **margen del período** (costo congelado al vender:
      `venta_lineas.costo_unitario`, migración incluida).
- [x] S2 Valor del inventario a costo y a venta, productos sin costo (aviso explícito en
      pantalla), días de cobertura por producto y dona de pagos + barras por día.
- [x] S3 Paquete de entrega: `README.md` (arquitectura, modelo, API, decisiones, límites),
      `docs/modelo-datos.md` (ER en mermaid, reglas por tabla, fórmulas),
      `docs/manual.md` (manual del dueño), `requirements.txt`.

## Comandos
- Pruebas: `.venv/bin/python -m pytest server/tests -q` → **79 pasan**.
- Servidor de prueba: `DB_PATH=/tmp/x.db MODO_DEMO=1 .venv/bin/python -m uvicorn server.app:app --port 8098`

## Log
- 2026-11-27 · T1 cerrado. `valor` del inventario pasa de precio de venta a costo:
  la base real queda con $0 al costo hasta que se carguen los 31 costos, y la
  interfaz lo dice explícitamente ("31 sin costo cargado").
- 2026-11-27 · T3 cerrado. Decisión: guardado único por documento y costo ponderado al
  fusionar líneas repetidas; documento duplicado se rechaza en vez de sumar de nuevo.
- 2026-11-27 · T4 cerrado. Motivos como catálogo cerrado con signo: sin eso el informe
  no puede separar compra de pérdida. El delta del conteo se muestra en palabras
  ("faltan 2") porque un "-2" suelto no se entiende en el mesón.
- 2026-11-27 · T5 cerrado. El plazo de entrega del proveedor es parte de la fórmula, no
  una constante: sin plazo cargado el punto de reorden cae al stock mínimo.
- 2026-11-27 · T6 cerrado. La utilidad histórica usa el costo congelado al vender; las
  30 boletas viejas sin costo se informan aparte (`lineas_sin_costo`) y la pantalla
  avisa que la ganancia está inflada hasta cargar los costos.
- 2026-11-27 · Deuda menor asumida: `/api/inventario` no expone `reorden` (quedó en
  `/api/reponer`, una sola fuente para el cálculo); el manual lo refleja.

