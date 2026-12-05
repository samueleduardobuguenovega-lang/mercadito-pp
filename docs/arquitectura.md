# Arquitectura y decisiones técnicas — Mercadito P&P

**Versión:** 1.0 · **Fecha:** 28-11-2026
**Estado:** describe lo construido (v3.0.0) y las decisiones que se mantienen. Cada decisión tiene
alternativa considerada, motivo y **condición de escape**: el hecho concreto que obligaría a
cambiarla. Sin condición de escape, una decisión es una opinión.

---

## 1. Resumen

Monolito modular de una sola pieza desplegable:

```
[navegador móvil]  HTML + CSS + JS sin build  ──fetch JSON──▶  [FastAPI]  ──▶  [SQLite WAL]
   static/            index.html, app.js, styles.css            server/app.py      datos/mercadito.db
```

- **Servidor:** Python 3.13 · FastAPI ≥ 0.115 · Uvicorn · Pydantic v2.
- **Persistencia:** SQLite con `journal_mode=WAL` y `foreign_keys=ON`.
- **Frontend:** una página (`static/index.html`), sin framework ni bundler, estado en un objeto
  `ESTADO` y pintado por funciones pequeñas.
- **Entrega:** imagen Docker (`mercadito-pp:3.0.0`), puerto 8090 → 8000, volumen `./datos`,
  `TZ=America/Santiago`, con metadatos de CasaOS.
- **Pruebas:** pytest + `TestClient` sobre la app real (79 pruebas, 10,2 s).

Cifras actuales: 42 rutas bajo `/api`, 13 tablas, `server/app.py` 1 883 líneas,
`static/app.js` 1 336 líneas.

---

## 2. Decisiones de arquitectura (ADR)

### ADR-01 — FastAPI en vez de Flask o Django · aceptada

**Contexto.** El sistema expone ~40 endpoints JSON y necesita validar cuerpos con reglas (precios
enteros, motivos cerrados, cantidades positivas). El equipo es una persona asistida por IA.

**Decisión.** FastAPI + Pydantic v2.

**Alternativas.**
- *Flask*: menos ceremonia, pero la validación se escribe a mano en cada endpoint; con 40 rutas eso
  son 40 lugares donde olvidar una regla.
- *Django + DRF*: trae ORM, admin y migraciones, pero impone un framework completo y un modelo de
  settings que no se necesita para una app de una sola pantalla.

**Motivo.** La validación declarativa es el corazón del sistema: *el servidor es la única fuente de
verdad* (ADR-04). Pydantic convierte esa regla en código y no en disciplina. Además `TestClient`
permite probar por HTTP real sin levantar un servidor.

**Escape.** Si el equipo crece a varias personas con formularios CRUD pesados, el admin de Django
ahorra más de lo que cuesta el cambio.

### ADR-02 — SQLite en vez de PostgreSQL · aceptada

**Contexto.** Un almacén, una caja, un dueño, volumen bajo. El operador no es administrador de
bases de datos.

**Decisión.** SQLite en archivo, WAL activo, respaldos por la API de backup.

**Alternativas.**
- *PostgreSQL*: robusto y concurrente, pero exige servicio, credenciales, puerto, copias con `pg_dump`
  y un contenedor más que mantener. Para este volumen, es infraestructura sin beneficio.
- *Archivos JSON/CSV*: sin transacciones ni integridad referencial; una venta a medias corrompe el
  inventario.

**Motivo.** El respaldo es copiar un archivo y el restore es reemplazarlo. `WAL` permite leer
mientras se escribe y evita bloqueos con un solo usuario. La integridad la da el motor, no el código.

**Escape (cualquiera de las tres).**
1. Dos o más cajas escribiendo a la vez de forma sostenida.
2. Segundo local con bodega propia.
3. La base supera ~2 GB o los informes tardan más de 1 s.

### ADR-03 — Frontend sin framework ni build · aceptada

**Contexto.** Una sola pantalla con pestañas (vender, productos, mercadería, informes), usada con una
mano, en un celular de gama media.

**Decisión.** HTML + CSS + JS plano, servido tal cual. Sin React, sin Vite, sin npm en producción.

**Alternativas.**
- *React/Vue + bundler*: resuelve estado compartido complejo y equipos grandes; acá agrega cadena de
  build, `node_modules` y un paso más para desplegar, sin quitar ningún problema real.
- *HTMX/Alpine*: razonable, pero el pintado con funciones ya funciona y está probado en el celular.

**Motivo.** Menos piezas, deploy de un `COPY`, cero dependencias que actualizar por seguridad. El
costo es que `app.js` crece en un solo archivo: se paga con funciones pequeñas y nombres claros.

**Escape.** Si aparecen tres o más vistas con estado compartido y navegación profunda, o si el
archivo pasa de ~2 500 líneas sin poder partirse por pestaña.

### ADR-04 — El servidor es la única fuente de verdad · aceptada

**Decisión.** Toda regla (stock no negativo, costo promedio, motivos válidos, rango de fechas, total
de la boleta) se valida en la API. La interfaz solo avisa; si la regla se rompe, se rompe en el
servidor con `400`/`409`.

**Motivo.** El navegador es reemplazable y manipulable. Un total calculado en el cliente es una
sugerencia. Esta decisión es la que hace que la suite de pruebas sirva de algo: prueba reglas, no
pantallas.

**Escape.** Ninguna. Es la regla que sostiene el resto.

### ADR-05 — Monolito modular en vez de servicios · aceptada

**Decisión.** Un proceso, un contenedor, un archivo de base. Los módulos son *fronteras lógicas*
(productos, ventas, mercadería, informes, respaldos), no despliegues separados.

**Motivo.** Un almacén no tiene el problema que resuelven los microservicios (escala independiente,
equipos separados, despliegues por dominio) y sí tiene el que crean (red, versionado de contratos,
observabilidad distribuida).

**Escape.** Con dos o más clientes reales que necesiten escalar distinto (por ejemplo, un portal
público de solo lectura con mucho tráfico), se separa esa lectura; no el núcleo.

### ADR-06 — Autenticación con PIN y sesión en base · aceptada

**Contexto.** Una persona, un dispositivo principal, uso detrás del mesón. Una contraseña compleja se
termina anotando en un papel pegado al mesón.

**Decisión.** Usuario + PIN; `PBKDF2-SHA256` con 150 000 iteraciones y sal por usuario; token de
sesión aleatorio guardado en la tabla `sesiones`; cookie `httpOnly`, `SameSite=Lax`, 30 días.

**Alternativas.**
- *JWT*: no aporta nada acá (no hay servicios que consuman el token) y agrega el problema de revocar.
- *OAuth / terceros*: dependencia externa para un login de una persona.

**Motivo.** Sesión en base = revocable, sobrevive reinicios y no exige firmar secretos.

**Escape / pendientes.** Rate limiting en `/login` (hoy no hay), PIN mínimo de 6 dígitos, flag
`Secure` cuando se publique con TLS.

### ADR-07 — Respaldos con la API de backup de SQLite · aceptada

**Decisión.** Copia consistente vía la API de backup del motor, respaldo diario automático, poda de
los antiguos, descarga y restauración desde el panel.

**Motivo.** Con WAL activo, copiar el archivo a mano puede producir una copia inconsistente. La API
del motor es la única forma correcta.

**Pendiente.** El respaldo vive junto a la base: un disco muerto se lleva los dos (RF-18: copia
externa cifrada).

### ADR-08 — Migraciones idempotentes en código, sin Alembic (por ahora) · aceptada

**Decisión.** `crear_tablas()` + `migrar()` corren al arrancar; miran `PRAGMA table_info` antes de
cada `ALTER`, así que repetirlas no rompe nada.

**Alternativas.** *Alembic*: correcto para un equipo y modelos que evolucionan mucho; hoy agrega
carpeta de versiones y un comando más para una sola persona.

**Escape.** Cuando haya que revertir una migración (hoy solo se agrega) o cuando dos ramas generen
migraciones incompatibles. Regla actual: respaldo antes de migrar y prueba contra una base vieja.

### ADR-09 — Entrega en Docker sobre CasaOS · aceptada

**Decisión.** Imagen propia, `restart: unless-stopped`, volumen `./datos`, zona horaria de Chile.

**Motivo.** El dueño no instala Python. El contenedor hace que el sistema sea un servicio más del
equipo, con la base fuera de la imagen para que sobreviva a las actualizaciones.

**Escape.** Si se necesita operar sin Docker, el venv documentado es el camino (ya probado).

---

## 3. Estructura del código y fronteras

| Capa | Archivo | Responsabilidad | No debe |
|---|---|---|---|
| Esquema | `server/app.py` → `crear_tablas`, `migrar` | tablas, columnas nuevas, datos por defecto | contener reglas de negocio |
| Dominio | `server/app.py` → endpoints | validar, calcular costo/stock, transacciones | pintar o devolver HTML |
| Persistencia | `db()` | conexión por request, `row_factory`, PRAGMAs | decidir reglas |
| Presentación | `static/app.js` | estado, llamadas, DOM | calcular totales ni decidir validez |

**Invariantes que ningún cambio puede romper**

1. Una operación de escritura, una transacción (venta, recepción, conteo, anulación).
2. El stock nunca queda negativo.
3. El costo de la línea de venta se copia al insertar, jamás se recalcula al leer.
4. Los motivos de movimiento salen del catálogo cerrado.
5. Un endpoint nuevo necesita su prueba en `server/tests/` en el mismo commit.

## 4. Deuda técnica reconocida

| # | Deuda | Costo de no pagarla | Plan |
|---|---|---|---|
| D-01 | `server/app.py` con 1 883 líneas y 42 rutas | cada cambio obliga a leer un archivo completo; el contexto de la IA se gasta en navegación | partir en routers: `db.py`, `schema.py`, `security.py`, `routers/{productos,ventas,mercaderia,informes,respaldos}.py`, sin cambiar una sola URL (F1) |
| D-02 | Sin CI | una regresión se descubre en producción, no en el push | GitHub Actions: `pytest` en cada push (F1) |
| D-03 | Sin rate limiting en `/login` | fuerza bruta del PIN en red local | contador por IP + bloqueo progresivo (F2) |
| D-04 | Sin service worker | no hay uso offline real; la PWA es solo un icono | caché de shell + cola de ventas offline (F3, decisión de producto) |
| D-05 | `app.js` monolítico de 1 336 líneas | mismo problema que D-01, del lado del navegador | separar por pestaña cuando se toque la próxima vez |
| D-06 | Sin medición de latencia | RNF-01 es un objetivo sin dato | prueba de carga mínima con `wrk`/`ab` sobre venta (F2) |
| D-07 | Historial git de un solo commit | no hay trazabilidad de decisiones en el código | commits por rebanada desde ahora (ver `docs/metodologia.md`) |

## 5. Qué NO se va a cambiar

- No se migra a PostgreSQL, React, Django ni microservicios **sin** que se cumpla una condición de
  escape escrita arriba. Cambiar de stack no es modernizar: es pagar de nuevo lo ya construido.
- No se agrega un ORM mientras el SQL directo siga siendo legible: hoy el esquema son 13 tablas y
  las consultas de informes usan agregaciones que un ORM vuelve más difíciles de leer.
- No se parte el repositorio en varios paquetes: un despliegue, un artefacto.

---

## 6. Cómo se verifica la arquitectura

- Las invariantes de la sección 3 se prueban en `server/tests/` (costo congelado, stock no negativo,
  motivos cerrados, totales del servidor).
- La frontera "el servidor es la única fuente de verdad" se comprueba buscando cálculo de precios en
  `static/app.js`; si aparece uno, es un defecto.
- Cualquier endpoint nuevo sin prueba se considera no entregado.
