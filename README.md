# Mercadito P&P

Sistema de ventas e inventario para un almacén de barrio. Pensado para usarse desde
el celular, con una mano, detrás del mesón.

La meta no es "una app que anota ventas": es que el dueño sepa **cuánto ganó**, **qué
le falta comprar** y **por qué cambió su stock**, sin tener que llevar cuentas aparte.

---

## Documentación

El README cuenta el producto; las reglas viven en `docs/`.

| Documento | Para qué |
|---|---|
| `docs/requerimientos.md` | qué debe hacer el sistema (RF/RNF/reglas) y qué prueba lo cubre |
| `docs/alcance.md` | qué queda fuera y bajo qué condición se revisa |
| `docs/arquitectura.md` | stack, 9 decisiones con su motivo y condición de escape, deuda técnica |
| `docs/metodologia.md` | cómo se trabaja: rebanadas, test-first, commits, releases, reglas de migración |
| `docs/hoja-de-ruta.md` | qué sigue, en fases verificables |
| `docs/modelo-datos.md` | tablas y relaciones |
| `docs/manual.md` | uso para el dueño del almacén |
| `AGENTS.md` | contexto operativo para asistentes de IA (comandos, fronteras) |

---

## 1. Qué hace

**Vender.** Buscar o escanear el producto, armar el carrito, cobrar en efectivo,
débito o transferencia. La boleta se puede anular: devuelve el stock y deja de contar
en los informes.

**Reponer.** La pestaña *Recibir* arma una recepción por lote: varios productos en un
solo guardado, con el documento del proveedor (factura, guía, boleta). Cada línea trae
cantidad y **costo unitario**, y el costo del producto se actualiza por promedio
ponderado, que es lo que hace un inventario serio cuando el proveedor cambia el precio.

**Contar.** La pestaña *Contar* registra el conteo físico. La diferencia con el sistema
no se "edita" en silencio: se guarda como movimiento con motivo `conteo`, con su costo,
así queda explicado y valorizado el faltante.

**Decidir cuándo pedir.** La pestaña *Reponer* calcula el punto de reorden:

```
venta diaria (últimos 30 días) × plazo de entrega del proveedor + stock mínimo
```

y muestra cuánto pedir para cubrir el plazo más 15 días de venta normal. Si el stock ya
está bajo el reorden, el producto aparece marcado "pedir ya".

**Entender el mes.** Informes por día, semana, mes y año con: vendido, boletas, ticket
promedio, **ganancia real** (vendido menos el costo de esa mercadería), plata dormida
en la bodega a costo, ranking de productos y gráficas de pagos y de ventas por día.
Si faltan costos cargados, la pantalla lo avisa en vez de mostrar una ganancia inflada.

**Kardex.** Cada producto tiene su historial: qué entró, qué salió, con qué motivo,
a qué costo, con qué documento y quién lo hizo.

**Cerrar caja.** Totales del día por forma de pago, lo contado en la caja y la
diferencia.

---

## 2. Cómo se levanta

### Opción A — Docker (recomendado para probar)

```bash
docker compose up -d
# abre http://localhost:8098
```

Los datos quedan en `datos/mercadito.db` (volumen montado, sobrevive a los reinicios).

### Opción B — local con Python

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# modo demo: entra como invitado, sin clave (solo para pruebas)
MODO_DEMO=1 .venv/bin/python -m uvicorn server.app:app --port 8098

# modo real
.venv/bin/python -m uvicorn server.app:app --port 8098
```

La primera vez que se abre en modo real pide crear el dueño y su PIN. El PIN se guarda
hasheado (PBKDF2-SHA256 con sal por usuario), nunca en texto plano.

Variables de entorno: `DB_PATH` (ruta de la base), `MODO_DEMO=1` (invitado),
`UMBRAL_STOCK` (stock mínimo por defecto de un producto nuevo).

---

## 3. Arquitectura

```
static/            interfaz: HTML + CSS + JS sin frameworks ni build
  index.html       todas las vistas, una sola página
  app.js           estado, llamadas a la API y pintado del DOM
  styles.css       mobile first, botones grandes, pensado para el pulgar
server/
  app.py           API FastAPI + acceso a SQLite + creación/migración del esquema
  tests/           suite de pruebas con pytest y TestClient
datos/             base de datos y respaldos
```

**Sin frameworks en el frontend** a propósito: es una app de un solo dueño que se usa
en un celular. Un bundler, un router y un store agregarían dependencias y tiempo de
build sin resolver ningún problema real de este caso. El estado vive en un objeto
`ESTADO` y cada vista se pinta con funciones pequeñas.

**El servidor es la única fuente de verdad.** Todas las reglas (stock negativo, costo
promedio, motivos válidos, rango de fechas) se validan en la API, no en el navegador.
La interfaz solo avisa; si la regla se rompe, se rompe en el servidor con un 400/409.

**SQLite** por el mismo motivo: una bodega, un archivo, respaldo que se copia a un
pendrive. Sin servidor de base de datos que mantener ni credenciales que rotar.

### Capas

| Capa | Archivo | Responsabilidad |
|---|---|---|
| Esquema y migraciones | `server/app.py` (`crear_tablas`) | tablas, columnas nuevas, datos por defecto |
| Reglas de negocio | `server/app.py` (endpoints) | validaciones, costos, atomicidad |
| Persistencia | `db()` | conexión por request, `row_factory`, transacción |
| Presentación | `static/app.js` | estado, llamadas, pintado |

---

## 4. Modelo de datos

```mermaid
erDiagram
    usuarios ||--o{ ventas : registra
    usuarios ||--o{ movimientos : registra
    usuarios ||--o{ recepciones : registra
    usuarios ||--o{ conteos : registra
    proveedores ||--o{ productos : abastece
    proveedores ||--o{ recepciones : entrega
    productos ||--o{ venta_lineas : "se vende en"
    productos ||--o{ movimientos : "tiene"
    productos ||--o{ recepcion_lineas : "llega en"
    productos ||--o{ conteo_lineas : "se cuenta en"
    ventas ||--|{ venta_lineas : contiene
    recepciones ||--|{ recepcion_lineas : contiene
    conteos ||--|{ conteo_lineas : contiene
```

Tablas principales:

- **productos** — nombre, precio, `precio_compra` (costo actual), stock, `stock_minimo`,
  categoría, `proveedor_id`, `sku_proveedor`, activo.
- **ventas / venta_lineas** — la boleta y su detalle. La línea guarda **el costo al
  momento de vender**, para que la utilidad de una boleta no cambie si después sube el
  costo de compra.
- **movimientos** — el kardex: cantidad con signo, `motivo` de un catálogo cerrado,
  costo unitario, usuario, fecha.
- **recepciones / recepcion_lineas** — la entrada de mercadería con documento y costo.
- **conteos / conteo_lineas** — el conteo físico: sistema, contado, diferencia,
  valorizado.
- **proveedores** — nombre, teléfono, **plazo de entrega en días** (alimenta el punto
  de reorden).
- **cierres** — cierre de caja: total esperado, contado y diferencia.

Catálogo de motivos (cerrado, validado en la API): `compra`, `devolucion`, `alta`,
`importacion` (suman), `venta`, `merma`, `robo` (restan), `ajuste`, `conteo` (cualquiera
de los dos signos). Con motivos libres el informe deja de servir para separar lo que
fue compra de lo que fue pérdida.

---

## 5. API

Todo bajo `/api`, sesión por cookie. Respuestas en JSON, errores con `detail`.

| Método | Ruta | Para qué |
|---|---|---|
| POST | `/instalar`, `/login`, `/logout` | alta del dueño, sesión |
| GET | `/estado` | si ya está instalado, quién está logueado |
| GET/POST/PATCH/DELETE | `/productos`, `/productos/{id}` | catálogo |
| GET | `/inventario` | tabla con valor, margen y aviso de stock |
| POST | `/ventas`, `/ventas/{id}/anular` | vender y anular |
| GET | `/resumen` | vendido, margen, costo, valor de bodega, rankings |
| GET | `/ranking/ventas` | ranking del período |
| POST/GET | `/recepciones` | entrada por lote |
| POST/GET | `/conteos` | conteo físico |
| GET | `/reponer` | punto de reorden y cuánto pedir |
| GET | `/movimientos` | kardex (filtros: producto, motivo, fechas) |
| GET | `/motivos` | catálogo de motivos |
| GET/POST | `/cierre` | caja del día |
| GET/POST/DELETE | `/proveedores` | proveedores y sus productos |
| GET/POST | `/respaldos`, `/respaldos/restaurar` | copias de seguridad |
| GET | `/exportar/inventario.xlsx`, POST `/importar` | planilla de Excel |
| GET | `/salud`, `/diagnostico` | estado del servicio |

---

## 6. Decisiones que vale la pena explicar

1. **El stock no se edita, se explica.** Toda variación pasa por `movimientos` con un
   motivo. Un faltante sin motivo es un faltante que nadie puede investigar.
2. **El costo se congela al vender.** La utilidad histórica no se reescribe cuando el
   proveedor cambia el precio. Lo que cambia es el costo del stock que queda.
3. **Costo por promedio ponderado en la recepción.** Comprar 100 a $2.500 y 20 a $1.750
   deja el costo en el promedio real, no en el último precio visto.
4. **El punto de reorden usa el plazo del proveedor.** Sin plazo, el cálculo no sirve:
   por eso `proveedores.plazo_entrega` es parte del modelo y no una constante escondida.
5. **Cuando faltan datos, la pantalla lo dice.** Si no hay costos cargados, la ganancia
   se marca como poco confiable en lugar de mostrar un número lindo y falso.
6. **Validación en el servidor.** La interfaz es una ayuda, no un guardia de seguridad.

---

## 7. Pruebas

```bash
.venv/bin/python -m pytest server/tests -q
```

79 pruebas: instalación y login, productos, ventas y anulación, stock negativo,
recepciones y costo promedio, motivos cerrados, conteo físico, punto de reorden,
utilidad del período, cierre de caja, respaldos e importación.

Cada regla de negocio tiene su prueba con un resultado esperado concreto; las pruebas
pasan por la API pública, no por funciones internas.

---

## 8. Límites conocidos

- Un local, un archivo, un dueño. No hay multi-tenant ni sincronización entre sucursales.
- Pensado para la red local o un servidor propio; no trae HTTPS ni proxy: eso lo pone
  quien lo despliegue.
- El respaldo automático es diario y local. Conviene copiar `datos/` a otro equipo.
- La rotación de inventario se muestra de forma indirecta (venta diaria y días de
  cobertura); no hay informe de rotación histórica por categoría.

---

## 9. Entrega

- `docs/manual.md` — manual de uso pantalla por pantalla, para el dueño.
- `docs/modelo-datos.md` — el modelo con el detalle de cada tabla y sus reglas.
- `odd/tasks/mercaderia-profesional.md` — plan de trabajo, tareas y bitácora.
