# Especificación de requisitos — Mercadito P&P

**Versión:** 1.0 · **Fecha:** 28-11-2026 · **Estado:** vigente
**Producto:** sistema de ventas e inventario para un almacén de barrio
**Alcance del documento:** qué debe hacer el sistema, con qué calidad y cómo se comprueba. Los
límites (lo que el sistema no hace y no va a hacer en esta etapa) están en `docs/alcance.md`.

Este documento describe el sistema **tal como está construido y verificado** al 28-11-2026, más los
requisitos acordados que todavía no tienen implementación. Cada requisito con implementación cita
dónde vive y qué prueba lo cubre: un requisito sin una prueba que pueda fallar es una intención, no
un requisito.

---

## 1. Contexto

### 1.1 Problema

El dueño de un almacén de barrio lleva tres cuentas separadas: la venta del día, lo que compró y lo
que tiene en la bodega. Esas tres cuentas no conversan, así que no puede responder tres preguntas
básicas: **cuánto ganó de verdad**, **qué le falta comprar** y **por qué cambió su stock**.

La causa no es falta de datos, es falta de modelo: si el costo de compra no queda pegado a cada
movimiento, la ganancia se calcula con un costo inventado; si el faltante se corrige editando el
stock, el motivo de la pérdida desaparece.

### 1.2 Objetivo del producto

Que el dueño, desde el celular y con una mano, cierre el día sabiendo:

1. cuánto vendió, cuántas boletas y cuál fue su **ganancia real** (vendido menos el costo de esa
   mercadería);
2. qué productos están bajo el punto de reorden y cuánto pedir;
3. por qué cambió cada unidad de stock, con documento y responsable.

### 1.3 Usuarios

| Actor | Descripción | Qué hace |
|---|---|---|
| **Dueño / operador** | Una sola persona con credenciales en la instalación. Es quien vende, recibe, cuenta y cierra caja. | Todo el sistema |
| **Titular del negocio (evaluador)** | No opera: revisa informes y respaldos. | Consulta puntual |
| **Invitado (modo demo)** | Acceso sin clave para mostrar el sistema en una clase o demo. | Solo lectura y datos de ejemplo |

No hay roles ni permisos diferenciados: la autenticación identifica a una persona, no autoriza
capas. Es una decisión de alcance, no un olvido (ver `docs/alcance.md`, A-03).

### 1.4 Restricciones del entorno

- Operación en un almacén: una caja, un mesón, un celular o un PC de escritorio.
- Conectividad inestable: la app debe ser usable en la red local, sin depender de internet.
- Sin presupuesto de infraestructura: corre en un equipo propio (CasaOS/Docker) o en un contenedor.
- El dueño no es técnico: la interfaz y los mensajes de error están en español, sin jerga.

---

## 2. Requisitos funcionales

Prioridad: **M** obligatorio (sin esto el producto no sirve), **S** deseable, **C** opcional.
Estado: `hecho` = implementado y con prueba en verde; `parcial` = implementado sin prueba propia;
`pendiente` = acordado sin implementación.

### RF-01 — Instalación y sesión · M · hecho

Crear el usuario dueño con PIN en la primera ejecución e iniciar/cerrar sesión después.

- El PIN se guarda hasheado (PBKDF2-SHA256, 150 000 iteraciones, sal por usuario); nunca en texto
  plano ni en logs.
- La sesión vive en la base (`sesiones`), no en memoria: un reinicio del servidor no bota al dueño.
- Dónde: `POST /api/instalar`, `/api/login`, `/api/logout`, `GET /api/estado`, `/api/yo`.
- Prueba: `server/tests/test_api.py`.

### RF-02 — Catálogo de productos · M · hecho

Alta, edición, baja lógica, búsqueda por nombre o código y edición rápida de precio/stock.

- Código de barras único cuando existe; producto sin código permitido.
- La baja es lógica (`activo = 0`): un producto vendido no se borra porque rompe el historial.
- Dónde: `/api/productos` (GET/POST/PUT/PATCH/DELETE), `PATCH /api/productos/{id}` para precio y
  stock mínimo.
- Prueba: `server/tests/test_api.py`.

### RF-03 — Proveedores · M · hecho

Alta, edición y baja de proveedores con plazo de entrega en días, que alimenta el punto de reorden.

- Un producto puede declarar proveedor y su SKU de proveedor.
- Dónde: `/api/proveedores`, `GET /api/proveedores/{id}/productos`.
- Prueba: `server/tests/test_proveedores.py`.

### RF-04 — Venta · M · hecho

Registrar una boleta con una o más líneas, cobrada en efectivo, débito o transferencia.

- Precio en pesos enteros; total calculado en el servidor, nunca en el navegador.
- La línea guarda **el costo al momento de vender** (costo congelado).
- El stock baja en la misma transacción; si una línea no tiene stock, la venta completa falla.
- Dónde: `POST /api/ventas`, `GET /api/ventas`.
- Prueba: `server/tests/test_api.py`, `server/tests/test_costo.py`, `server/tests/test_utilidad.py`.

### RF-05 — Anulación de boleta · M · hecho

Anular una venta devuelve el stock y la excluye de los informes; no borra el registro.

- La anulación queda con fecha y usuario: el hecho de haber anulado es auditable.
- Dónde: `POST /api/ventas/{id}/anular`.
- Prueba: `server/tests/test_api.py`.

### RF-06 — Kardex de movimientos · M · hecho

Historial por producto: qué entró, qué salió, con qué motivo, a qué costo, con qué documento y quién.

- Motivos de un catálogo cerrado, validado en la API: `compra`, `devolucion`, `alta`, `importacion`
  (suman); `venta`, `merma`, `robo` (restan); `ajuste`, `conteo` (cualquiera de los dos signos).
- Dónde: `GET/POST /api/movimientos`, `GET /api/motivos`.
- Prueba: `server/tests/test_api.py`.

### RF-07 — Recepción de mercadería por lote · M · hecho

Recibir varios productos en un solo guardado, con documento del proveedor (factura, guía, boleta).

- Cada línea trae cantidad y costo unitario; el costo del producto se actualiza por **promedio
  ponderado**, no por reemplazo.
- La recepción y sus líneas se guardan en una sola transacción.
- Dónde: `POST/GET /api/recepciones`, `GET /api/recepciones/{id}`.
- Prueba: `server/tests/test_recepciones.py`, `server/tests/test_costo.py`.

### RF-08 — Conteo físico · S · hecho

Registrar el conteo real y guardar la diferencia como movimiento con motivo `conteo`, valorizado.

- El stock no se "edita" en silencio: el faltante queda explicado y con costo.
- Dónde: `POST/GET /api/conteos`.
- Prueba: `server/tests/test_conteos.py`.

### RF-09 — Punto de reorden · M · hecho

Calcular cuándo y cuánto pedir por producto:

```
reorden          = venta diaria (30 días) × plazo de entrega del proveedor + stock mínimo
cantidad sugerida = lo necesario para cubrir el plazo de entrega + 15 días de venta normal
```

- Si el stock está bajo el reorden, el producto se marca "pedir ya".
- Dónde: `GET /api/reponer`.
- Prueba: `server/tests/test_reponer.py`.

### RF-10 — Informes del período · M · hecho

Vendido, boletas, ticket promedio, ganancia real, plata dormida en bodega a costo, ranking de
productos y series por día, con filtros día/semana/mes/año.

- Si hay productos sin costo cargado, la pantalla lo advierte en vez de mostrar una ganancia inflada.
- Dónde: `/api/resumen`, `/api/ranking/ventas`.
- Prueba: `server/tests/test_informes.py`, `server/tests/test_utilidad.py`.

### RF-11 — Cierre de caja · S · hecho

Total esperado del día por forma de pago, monto contado y diferencia, guardado con fecha.

- Dónde: `GET/POST /api/cierre`.
- Prueba: `server/tests/test_informes.py`.

### RF-12 — Inventario valorizado y exportación · S · hecho

Tabla de inventario con valor a costo, margen y aviso de stock, exportable a XLSX.

- Dónde: `GET /api/inventario`, `GET /api/exportar/inventario.xlsx`.
- Prueba: `server/tests/test_costo.py`.

### RF-13 — Importación de catálogo · C · hecho

Cargar productos desde CSV o XLSX con mapeo de columnas y reporte de filas rechazadas.

- Dónde: `POST /api/importar`, `POST /api/importar/archivo`.
- Prueba: `server/tests/test_api.py`.

### RF-14 — Respaldos · M · hecho

Crear, listar, descargar y restaurar respaldos de la base, con respaldo diario y poda automática.

- Se usa la API de backup de SQLite (copia consistente con WAL activo), no una copia de archivo.
- Dónde: `/api/respaldos`, `/api/respaldos/descargar`, `/api/respaldos/restaurar`.
- Prueba: `server/tests/test_api.py`.

### RF-15 — Salud y diagnóstico · S · hecho

Estado del servicio y diagnóstico de instalación (versión, ruta de base, existencia de esquema).

- Dónde: `GET /api/salud`, `POST /api/diagnostico`.
- Prueba: `server/tests/test_api.py`.

### RF-16 — Modo demo · C · hecho

`MODO_DEMO=1` entra como invitado y permite cargar datos de ejemplo para mostrar el sistema.

- Dónde: variable de entorno + `POST /api/demo/cargar`.
- Prueba: `server/tests/test_api.py`.

### RF-17 — App instalable (PWA) · S · parcial

`manifest.json` con `display: standalone`, icono e inicio en `/`, para agregarla a la pantalla de
inicio del celular.

- Falta: service worker y caché offline. Sin ellos no hay funcionamiento sin red.
- Dónde: `static/manifest.json`, `static/index.html`.
- Verificación: manual (instalar en el celular). No hay prueba automatizada.

### RF-18 — Respaldo cifrado fuera del equipo · C · pendiente

Copiar el respaldo diario a un destino externo (pendrive o nube propia) y cifrarlo.

- Hoy el respaldo vive junto a la base: si el equipo muere, mueren los dos.
- Criterio de aceptación: un respaldo descargado se restaura en una instalación limpia y devuelve
  exactamente los totales del día anterior.

---

## 3. Requisitos no funcionales

| ID | Requisito | Métrica / criterio | Estado |
|---|---|---|---|
| RNF-01 | Latencia de venta | Registrar una venta de 5 líneas en menos de 300 ms p95 en red local | objetivo, sin medición registrada |
| RNF-02 | Disponibilidad de sesión | Reiniciar el contenedor no cierra la sesión del dueño | hecho (sesión en base) |
| RNF-03 | Integridad de datos | Toda venta, recepción o conteo se escribe en una sola transacción; stock nunca negativo; `foreign_keys=ON` y `journal_mode=WAL` | hecho |
| RNF-04 | Seguridad de credenciales | PIN con PBKDF2-SHA256, 150 000 iteraciones, sal por usuario; cookie `httpOnly`, `SameSite=Lax`, 30 días | hecho; falta rate limiting y flag `Secure` en producción |
| RNF-05 | Respaldo y recuperación | RPO ≤ 24 h (respaldo diario automático + manual); RTO < 10 min (restaurar desde el panel) | hecho en local; destino externo pendiente (RF-18) |
| RNF-06 | Portabilidad | Se levanta con `docker compose up` en amd64; los datos son un archivo SQLite | hecho |
| RNF-07 | Usabilidad en mesón | Botones ≥ 44 px, controles alcanzables con el pulgar, texto ampliable desde la barra superior | hecho |
| RNF-08 | Idioma y moneda | Interfaz en español; precios en pesos enteros (CLP), sin decimales | hecho |
| RNF-09 | Mantenibilidad | Suite completa en menos de 15 s (medido: 79 pruebas, 10,2 s) | hecho; falta CI |
| RNF-10 | Privacidad | La base y los respaldos no entran al repositorio (`datos/` ignorado); sin datos de terceros | hecho |
| RNF-11 | Compatibilidad | Chrome y Safari móviles de las últimas dos versiones | verificado manual en Android |
| RNF-12 | Observabilidad mínima | `GET /api/salud` responde estado y versión; log de uvicorn a archivo | hecho |

---

## 4. Reglas de negocio

| ID | Regla | Por qué |
|---|---|---|
| RN-01 | Los precios se guardan en pesos enteros. | El peso no tiene centavos en la práctica; los decimales generan diferencias de caja. |
| RN-02 | La línea de venta guarda el costo vigente al momento de vender. | La utilidad de una boleta vieja no puede cambiar porque subió el costo de compra. |
| RN-03 | En una recepción, el costo del producto pasa a promedio ponderado. | Es lo que hace un inventario serio cuando el proveedor cambia el precio. |
| RN-04 | Los motivos de movimiento son un catálogo cerrado. | Con motivos libres el informe deja de separar compra de pérdida. |
| RN-05 | El stock no puede quedar negativo. | Un stock negativo es un dato imposible: esconde un error de carga. |
| RN-06 | Anular devuelve el stock y excluye la boleta de los informes. | Corregir un error no puede dejar huella en los totales. |
| RN-07 | El reorden usa venta diaria de 30 días × plazo de entrega + stock mínimo. | Une lo que se vende con lo que demora el proveedor. |
| RN-08 | El conteo genera un movimiento valorizado, no una edición de stock. | El faltante tiene que quedar explicado, no desaparecer. |
| RN-09 | Las fechas de informes y del respaldo diario usan `America/Santiago`. | Un cierre de caja a las 21:00 no puede caer en el día siguiente. |
| RN-10 | Una instalación, un dueño. | No hay roles ni permisos porque no hay equipo: es un negocio de una persona. |

---

## 5. Trazabilidad

| Requisito | Endpoints | Prueba |
|---|---|---|
| RF-01 | `/instalar`, `/login`, `/logout`, `/estado`, `/yo` | `test_api.py` |
| RF-02 | `/productos` | `test_api.py` |
| RF-03 | `/proveedores` | `test_proveedores.py` |
| RF-04, RF-05 | `/ventas`, `/ventas/{id}/anular` | `test_api.py`, `test_costo.py`, `test_utilidad.py` |
| RF-06 | `/movimientos`, `/motivos` | `test_api.py` |
| RF-07 | `/recepciones` | `test_recepciones.py`, `test_costo.py` |
| RF-08 | `/conteos` | `test_conteos.py` |
| RF-09 | `/reponer` | `test_reponer.py` |
| RF-10, RF-11 | `/resumen`, `/ranking/ventas`, `/cierre` | `test_informes.py`, `test_utilidad.py` |
| RF-12 | `/inventario`, `/exportar/inventario.xlsx` | `test_costo.py` |
| RF-13 | `/importar` | `test_api.py` |
| RF-14 | `/respaldos*` | `test_api.py` |
| RF-15 | `/salud`, `/diagnostico` | `test_api.py` |
| RF-16 | `/demo/cargar` | `test_api.py` |
| RF-17 | `manifest.json` | manual |
| RF-18 | — | pendiente |

Cobertura medida al 28-11-2026: **79 pruebas en verde en 10,2 s**, 42 rutas bajo `/api`,
13 tablas. La suite se corre con `pytest` desde `server/` o desde la raíz con el venv del proyecto.

---

## 6. Criterios de aceptación del producto

El sistema se considera terminado para esta etapa cuando:

1. Un almacén real lo usa durante un mes sin planillas paralelas.
2. El cierre de caja del día cuadra contra el cajón, con diferencia explicada.
3. La ganancia del mes se calcula sin productos sin costo cargado.
4. Un respaldo descargado se restaura en un equipo distinto y los totales coinciden.
5. Toda regla de negocio de la sección 4 tiene una prueba que falla si se rompe.

Los puntos 1 y 4 todavía no se cumplen: ver `docs/hoja-de-ruta.md`.
