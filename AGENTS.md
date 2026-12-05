# AGENTS.md — contexto operativo para agentes

Sistema de ventas e inventario para un almacén de barrio. Este archivo es el contexto mínimo para
trabajar en el repositorio sin adivinar. Las reglas de negocio y el alcance no se repiten acá:
viven en `docs/requerimientos.md`, `docs/alcance.md` y `docs/arquitectura.md`.

## Stack y versiones exactas

| Pieza | Versión |
|---|---|
| Python | 3.13 (imagen `python:3.13-slim`) |
| FastAPI | ≥ 0.115, < 1.0 |
| Uvicorn | ≥ 0.30, < 1.0 |
| Pydantic | ≥ 2.7, < 3.0 |
| openpyxl | ≥ 3.1, < 4.0 |
| pytest + httpx | ≥ 8.0 / ≥ 0.27 |
| SQLite | el del intérprete, `WAL` + `foreign_keys=ON` |
| Imagen Docker | `mercadito-pp:3.0.0` (puerto 8090 → 8000) |

Frontend: HTML + CSS + JS sin framework ni build. No hay `package.json` y no debe haberlo.

## Comandos

```bash
# entorno
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# servidor (desarrollo, entra como invitado sin clave)
MODO_DEMO=1 .venv/bin/python -m uvicorn server.app:app --reload --port 8098

# suite completa (79 pruebas, ~10 s)
.venv/bin/python -m pytest -q

# una prueba
.venv/bin/python -m pytest server/tests/test_costo.py -q

# contenedor
docker compose up -d --build     # http://localhost:8090
docker compose logs -f mercadito
```

Variables: `DB_PATH` (ruta de la base), `MODO_DEMO=1` (invitado), `UMBRAL_STOCK` (stock mínimo por
defecto). La base y los respaldos viven en `datos/`, que está fuera del repositorio.

## Estructura

```
static/        index.html (una página), app.js (estado + llamadas + pintado), styles.css, manifest.json
server/app.py  API FastAPI, esquema, migraciones, reglas, respaldos
server/tests/  pytest con TestClient sobre la app real
docs/          requerimientos, alcance, arquitectura, metodología, modelo de datos, manual, hoja de ruta
datos/         base SQLite y respaldos (ignorado por git)
```

## Estilo

- Español neutro en documentos, mensajes de la interfaz, nombres de columna y comentarios.
- Identificadores de código en español cuando nombran dominio (`venta_lineas`, `precio_compra`), en
  inglés cuando son convención del framework (`Request`, `Depends`).
- Precios en pesos enteros; fechas ISO en la base, `America/Santiago` en los cálculos de "hoy".
- Los mensajes de error dicen qué corregir, no "error inesperado".

Snippet del patrón esperado en un endpoint nuevo:

```python
@app.post("/api/conteos")
def crear_conteo(body: ConteoIn, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    usuario = requiere(sesion)
    with db() as con, con:                     # una operación, una transacción
        ...
    return {"id": cid}
```

## Fronteras

**Always**
- Correr la suite antes de decir que algo quedó listo y pegar el resultado real.
- Validar toda regla en el servidor; la interfaz solo avisa.
- Escribir la prueba junto con el cambio, en `server/tests/`.
- Actualizar el documento afectado en el mismo cambio (`requerimientos`, `manual`, `modelo-datos`).
- Mantener la migración idempotente (`PRAGMA table_info` antes de cada `ALTER`).
- Usar la API de backup de SQLite para respaldos, nunca copiar el archivo con WAL activo.

**Ask first**
- Cambiar el esquema de una tabla existente (exige respaldo y prueba contra base vieja).
- Cambiar una ruta o el contrato de la API (rompe la interfaz y la versión).
- Reemplazar una dependencia del stack.
- Tocar `server/tests/` existentes: los tests que ya pasan no se editan para acomodar código.
- Publicar el servicio fuera de la red local.

**Never**
- Guardar credenciales, PIN, datos del negocio o bases en el repositorio.
- Calcular precios, totales o costos en `static/app.js`.
- Aflojar una regla de negocio (stock negativo, motivos libres, anulación silenciosa) para que pase
  una prueba.
- Agregar bundler, npm, ORM o framework de frontend sin una decisión escrita en `docs/arquitectura.md`.
- Borrar o reescribir historia de git, ni commitear con otra identidad.

## Si algo no está claro

El orden de consulta es: `docs/requerimientos.md` (qué debe hacer), `docs/alcance.md` (si corresponde
hacerlo), `docs/arquitectura.md` (dónde y cómo), `docs/metodologia.md` (cómo se entrega). Si la
respuesta no está en ninguno, es una decisión de producto: se pregunta, no se inventa.
