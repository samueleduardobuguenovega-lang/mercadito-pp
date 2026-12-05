# Alcance y límites — Mercadito P&P

**Versión:** 1.0 · **Fecha:** 28-11-2026
**Para qué sirve este documento:** fijar qué entra, qué queda fuera y bajo qué condiciones cambia.
Los requisitos funcionales están en `docs/requerimientos.md`.

Un proyecto sin límites escritos no está incompleto: está sin terminar nunca. Este documento existe
para poder decir "eso no es un pendiente, es una decisión" cuando alguien pida facturación
electrónica, una app en la tienda de Android o una segunda caja.

---

## 1. Alcance incluido (v3.0.0)

| Bloque | Entra | Estado |
|---|---|---|
| Venta en mesón | carrito, tres formas de pago, boleta, anulación | hecho |
| Catálogo | productos, código de barras, precio, stock mínimo, baja lógica, importación CSV/XLSX | hecho |
| Mercadería | recepción por lote con documento, costo promedio ponderado, conteo físico, kardex | hecho |
| Compras | proveedores con plazo de entrega, punto de reorden y cantidad sugerida | hecho |
| Informes | vendido, boletas, ticket, ganancia real, valor de bodega, rankings, series por día | hecho |
| Caja | cierre diario por forma de pago con diferencia | hecho |
| Operación | respaldos (crear, descargar, restaurar, poda, diario), salud, diagnóstico | hecho |
| Acceso | instalación con PIN, sesión persistente en base, modo demo | hecho |

## 2. Fuera de alcance

Estas cosas **no son pendientes**: son decisiones. Cada una tiene su motivo y su condición de
revisión. Si el negocio cambia lo suficiente, se reabre la decisión, no se "agrega rápido".

| # | Queda fuera | Motivo | Se revisa si… |
|---|---|---|---|
| A-01 | Facturación electrónica ante el SII | Es un dominio regulatorio propio (folios, firma, certificación) que no se resuelve con una tabla más. | El negocio necesita emitir documentos tributarios, no comprobantes internos. |
| A-02 | Boleta impresa en impresora térmica | Hoy la boleta es digital y se anula desde el panel; una impresora agrega hardware y soporte. | Se compra una térmica de 58 mm y se acepta el costo de drivers. |
| A-03 | Roles, permisos y multi-usuario | Una instalación es de una persona. Agregar roles sin un equipo real agrega superficie de error sin resolver nada. | Trabajan dos o más personas con responsabilidades distintas. |
| A-04 | Multi-sucursal y consolidación | El modelo asume una bodega y un stock. Consolidar exige stock por ubicación y transferencias entre locales. | Existe un segundo local con bodega propia. |
| A-05 | Varias cajas simultáneas | SQLite con WAL aguanta lecturas concurrentes, pero la operación de una caja a la vez es una decisión de diseño, no una limitación accidental. | Dos mesones venden al mismo tiempo. |
| A-06 | Cuenta corriente de clientes (fiado) | Es crédito: exige saldo por cliente, vencimientos y cobranza. | El almacén fía y pierde la cuenta. |
| A-07 | Catálogo público o e-commerce | El sistema es interno; no hay vidriera ni pedidos online. | Se quiere vender por internet. |
| A-08 | Compras automáticas al proveedor | El sistema sugiere cuánto pedir; no emite la orden ni se integra con el proveedor. | Hay un proveedor con API. |
| A-09 | Contabilidad y remuneraciones | El sistema entrega ventas y márgenes, no libros contables ni liquidaciones. | El contador pide un formato específico (hoy se exporta a XLSX). |
| A-10 | App nativa (Play Store / App Store) | Es una PWA: se agrega a la pantalla de inicio sin tienda, sin firma y sin revisión. | Se necesita cámara nativa, notificaciones push o trabajo offline serio. |
| A-11 | Multi-idioma | El usuario es uno y habla español. | Se vende a otro mercado. |
| A-12 | Sincronización entre dispositivos | El servidor es la única fuente de verdad. Replicar exige resolución de conflictos. | Se opera desde dos equipos sin red común. |
| A-13 | Reconocimiento de producto por foto / IA | No resuelve un problema del mesón: el código de barras ya está. | — (no se prevé) |
| A-14 | Panel para proveedores | El proveedor no entra al sistema. | Se acuerda un portal con un proveedor grande. |

## 3. Supuestos

Si alguno de estos deja de ser cierto, el diseño deja de ser válido y hay que revisarlo antes de
seguir agregando funciones.

- **S-01** Un almacén, un dueño, una caja. El volumen esperado es de decenas de ventas diarias y
  hasta unos pocos miles de productos.
- **S-02** Hay un equipo encendido que corre el contenedor (CasaOS, mini PC, servidor propio) y los
  dispositivos lo alcanzan por red local.
- **S-03** El celular del dueño tiene navegador moderno y cámara para leer códigos de barras.
- **S-04** Los precios son pesos enteros y las ventas se cobran en pesos.
- **S-05** El dueño puede cargar el costo de compra de lo que recibe. Si no lo hace, la ganancia se
  muestra incompleta y el sistema lo advierte.
- **S-06** La base cabe en un archivo de pocos cientos de MB. No hay retención masiva de imágenes ni
  archivos adjuntos.

## 4. Dependencias externas

| Dependencia | Uso | Riesgo si falta |
|---|---|---|
| Python 3.13 + FastAPI + Uvicorn | servidor | el sistema no levanta |
| SQLite (incluido en Python) | persistencia | — |
| Docker / Docker Compose | despliegue | se puede correr con venv local |
| Navegador del celular | interfaz | — |
| Túnel o proxy con TLS | publicar fuera de la LAN | sin TLS, no exponer a internet |
| openpyxl | exportación e importación XLSX | se pierde el informe en planilla |

Sin dependencias de nube, credenciales de terceros ni servicios pagos.

## 5. Riesgos

| ID | Riesgo | Probabilidad | Impacto | Mitigación actual | Mitigación pendiente |
|---|---|---|---|---|---|
| R-01 | Pérdida de datos por falla del equipo | media | alto | respaldo diario + manual, restauración desde el panel | RF-18: copia externa cifrada |
| R-02 | Base corrupta por copia a mano con WAL activo | media | alto | se usa la API de backup de SQLite | documentar en el manual "no copiar el archivo a mano" |
| R-03 | Deuda estructural: `server/app.py` de 1 883 líneas | alta (ya ocurre) | medio | suite de 79 pruebas que sostiene el refactor | partir en routers sin cambiar la API (ver hoja de ruta F1) |
| R-04 | Migración que rompe una base existente | media | alto | migración idempotente (`PRAGMA table_info` antes de cada `ALTER`) + respaldo previo | probar la migración contra una base vieja en CI |
| R-05 | PIN débil o filtrado | media | alto | PBKDF2 150k, cookie `httpOnly` | rate limiting en `/login`, PIN mínimo de 6 dígitos |
| R-06 | Publicar sin TLS | baja | alto | solo LAN, o túnel con TLS para demos | documentar el único camino de publicación aceptado |
| R-07 | Cambio de alcance encubierto ("agreguemos facturación") | alta | medio | este documento | reabrir la tabla A-xx por escrito antes de codificar |

## 6. Cómo cambia el alcance

1. **Se escribe primero**: qué se quiere, para qué, y qué requisito nuevo o modificado implica.
2. **Se revisa contra el alcance**: si cae en A-01…A-14, se reabre esa decisión explícitamente; no
   se implementa "de pasada".
3. **Se actualiza este documento y `docs/requerimientos.md`** en el mismo commit que el código.
4. **Se mide**: si el cambio toca el modelo de datos, exige respaldo previo y migración idempotente.

Regla dura: **código sin requisito es deuda; requisito sin prueba es una intención.**
