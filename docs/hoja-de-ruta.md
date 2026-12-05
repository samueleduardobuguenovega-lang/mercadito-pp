# Hoja de ruta — Mercadito P&P

**Versión:** 1.0 · **Fecha:** 28-11-2026
**Regla de esta hoja:** cada fase tiene un resultado que se puede verificar. Si no se puede
comprobar, no es una fase, es un deseo.

Estado de partida (v3.0.0): 42 endpoints, 13 tablas, 79 pruebas en verde en 10,2 s, un solo commit.

---

## F0 — Oficializar el proyecto · hecho con este cambio

| Entregable | Estado |
|---|---|
| `docs/requerimientos.md` con RF/RNF/RN y trazabilidad | hecho |
| `docs/alcance.md` con lo que queda fuera y por qué | hecho |
| `docs/arquitectura.md` con 9 ADR y condición de escape | hecho |
| `docs/metodologia.md` con ciclo, DoD y reglas de migración | hecho |
| `AGENTS.md` operativo | hecho |
| Índice de documentación en el README | hecho |

**Verificación:** `python -m pytest -q` sigue en 79 verdes; los documentos citan rutas y pruebas que
existen en el repositorio.

## F1 — Estructura sostible (1 a 2 sesiones)

Objetivo: que agregar la próxima función no obligue a leer 1 883 líneas.

1. Partir `server/app.py` en módulos **sin cambiar una sola URL**:
   `db.py` (conexión y PRAGMAs), `schema.py` (`crear_tablas`, `migrar`), `security.py` (PIN, sesión),
   `routers/productos.py`, `routers/ventas.py`, `routers/mercaderia.py`, `routers/informes.py`,
   `routers/respaldos.py`, `main.py` (app y CORS).
2. Separar `static/app.js` por pestaña (`venta.js`, `productos.js`, `mercaderia.js`, `informes.js`).
3. GitHub Actions: `pytest` en cada push y en cada PR, con SQLite en `/tmp`.
4. `ruff` en modo check (sin reformatear todo de una vez).

**Criterio de aceptación:** la suite sigue en 79 verdes sin tocar ningún test; `git diff` no cambia
ninguna ruta de la API; el CI corre en menos de 2 minutos; `app.py` deja de existir como archivo único.

**Riesgo:** refactor sin red de seguridad si se hace de a poco con la suite roja. Regla: refactor y
cambio de comportamiento nunca en el mismo commit.

## F2 — Endurecer para uso diario (1 sesión)

1. Rate limiting en `/login` (por IP, bloqueo progresivo) + PIN mínimo de 6 dígitos.
2. `Secure` en la cookie cuando se sirva por TLS; documentar el único camino de publicación
   aceptado (túnel o proxy con TLS).
3. Medir latencia real de venta (objetivo RNF-01: < 300 ms p95) y registrarla.
4. Copia externa del respaldo diario, cifrada (RF-18): pendrive o destino propio.
5. Ensayo de restauración documentado: restaurar en un equipo distinto y comparar totales.

**Criterio de aceptación:** un intento de fuerza bruta al PIN se bloquea después de N intentos; el
informe de latencia existe con número; un respaldo restaurado en otro equipo da los mismos totales
del día anterior.

## F3 — Uso real en el almacén (decisión de negocio primero)

Antes de escribir código:

- Confirmar con el dueño el flujo real de un día (apertura, venta, recepción, cierre).
- Decidir si el uso offline es requisito o comodidad. Si es requisito, cambia la arquitectura:
  cola local de ventas y resolución al reconectar (no es un service worker decorativo).

Si se decide que sí:

1. Service worker con caché del shell (la app abre sin red).
2. Cola de ventas en `localStorage` con reintento al reconectar y aviso visible de "sin sincronizar".
3. Prueba de que una venta offline no se duplica al sincronizar.

**Criterio de aceptación:** modo avión, vender 3 boletas, volver la red, las 3 quedan registradas
exactamente una vez.

## F4 — Solo si el negocio lo pide (no iniciar sin evidencia)

| Disparador | Trabajo |
|---|---|
| Segundo local | stock por ubicación, transferencias, informes consolidados |
| Segunda caja simultánea | migrar a PostgreSQL (ADR-02, condición de escape) |
| Necesidad de boleta tributaria | integración con proveedor de facturación electrónica (A-01) |
| Contador pide formato | exportación contable además del XLSX actual |

Ninguno de estos se implementa "por si acaso": cada uno exige reabrir `docs/alcance.md`.

---

## Orden recomendado

**F1 → F2 → F3 → F4.** F1 no cambia comportamiento y baja el costo de todo lo que viene; F2 evita
perder datos o credenciales; F3 es lo único que agrega valor visible al dueño; F4 depende del
negocio, no del código.

Lo que no se hace en esta hoja: funciones nuevas antes de F1. Agregar una función sobre un archivo
de 1 883 líneas es cobrar el interés antes que el capital.
