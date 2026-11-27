# Modelo de datos

SQLite, un archivo, sin servidor. Las fechas se guardan en UTC (`datetime('now')`) y se
leen en hora local (`date(creado_en, 'localtime')`), para que "hoy" coincida con el día
del almacén y no con el de Greenwich.

## Diagrama

```mermaid
erDiagram
    usuarios ||--o{ sesiones : "abre"
    usuarios ||--o{ ventas : registra
    usuarios ||--o{ movimientos : registra
    usuarios ||--o{ recepciones : registra
    usuarios ||--o{ conteos : registra
    usuarios ||--o{ cierres : cierra
    proveedores ||--o{ productos : abastece
    proveedores ||--o{ recepciones : entrega
    productos ||--o{ venta_lineas : "se vende en"
    productos ||--o{ movimientos : "tiene"
    productos ||--o{ recepcion_lineas : "llega en"
    productos ||--o{ conteo_lineas : "se cuenta en"
    ventas ||--|{ venta_lineas : contiene
    recepciones ||--|{ recepcion_lineas : contiene
    conteos ||--|{ conteo_lineas : contiene

    productos {
        int id PK
        text codigo "UNIQUE, código de barras"
        text nombre
        int precio "precio de venta, pesos"
        real precio_compra "costo actual"
        real stock
        real stock_minimo "colchón para el punto de reorden"
        text categoria
        text unidad
        int proveedor_id FK
        text sku_proveedor
        int activo
        text actualizado_en
    }
    ventas {
        int id PK
        int total
        text pago "efectivo|debito|transferencia"
        int usuario_id FK
        int anulada
        text anulada_en
        text creado_en
    }
    venta_lineas {
        int id PK
        int venta_id FK
        int producto_id FK
        text nombre "copiado al vender"
        int precio "copiado al vender"
        real cantidad
        real costo_unitario "congelado al vender"
    }
    movimientos {
        int id PK
        int producto_id FK
        real cantidad "con signo"
        text motivo "catálogo cerrado"
        real costo_unitario
        text documento
        int usuario_id FK
        text creado_en
    }
    recepciones {
        int id PK
        int proveedor_id
        text documento "factura, guía, boleta"
        text fecha
        real unidades
        real total_costo
        text notas
        int usuario_id FK
    }
    recepcion_lineas {
        int id PK
        int recepcion_id FK
        int producto_id FK
        real cantidad
        real costo_unitario
        real costo_anterior
        real costo_nuevo
    }
    conteos {
        int id PK
        text notas
        real unidades_sistema
        real unidades_contadas
        real diferencia
        real valor_diferencia
        int usuario_id FK
        text creado_en
    }
    conteo_lineas {
        int id PK
        int conteo_id FK
        int producto_id FK
        real sistema
        real contado
        real diferencia
        real costo_unitario
    }
    proveedores {
        int id PK
        text nombre
        text rut
        text contacto
        text telefono
        text direccion
        int plazo_pago "días"
        int plazo_entrega "días: alimenta el punto de reorden"
        text notas
        int activo
    }
    cierres {
        int id PK
        text fecha "UNIQUE: un cierre por día"
        int efectivo
        int debito
        int transferencia
        int total
        int contado
        int diferencia
        int usuario_id FK
    }
    usuarios {
        int id PK
        text usuario "UNIQUE"
        text pin_hash "PBKDF2-SHA256"
        text pin_salt
    }
    sesiones {
        text token PK
        int usuario_id FK
        int expira
    }
```

## Reglas por tabla

### productos
- `codigo` es único cuando existe; puede quedar vacío (producto sin código de barras).
- `precio` y `precio_compra` están en pesos enteros: no se manejan centavos sueltos,
  que en un almacén solo generan diferencias de caja.
- `unidad` es texto libre (`und`, `kg`, `lt`); el stock es real porque hay productos
  que se venden por peso.
- Borrar un producto **no** lo elimina: `activo = 0`. Las ventas viejas siguen apuntando
  a él y el kardex tiene que poder mostrar su nombre.
- `stock_minimo` es el colchón. Cumple dos papeles: dispara el aviso de stock crítico y
  entra en la fórmula del punto de reorden.

### ventas / venta_lineas
- `nombre` y `precio` se copian a la línea: si mañana el producto cambia de precio o de
  nombre, la boleta de ayer sigue diciendo lo que se cobró.
- `costo_unitario` se congela al vender, con el costo que tenía el producto en ese
  momento. Es lo que permite calcular la utilidad histórica sin reescribirla cuando el
  proveedor sube el precio.
- `anulada = 1` no borra nada: la boleta deja de contar en informes y devuelve el stock
  con el motivo `anulacion`.
- `total` se calcula en el servidor a partir de las líneas, nunca se recibe del cliente.

### movimientos (kardex)
- Toda variación de stock pasa por acá. No hay endpoint que escriba `productos.stock`
  sin dejar su movimiento.
- `cantidad` con signo: positiva entra, negativa sale.
- `motivo` pertenece a un catálogo cerrado y el signo tiene que corresponder:

  | motivo | signo | cuándo |
  |---|---|---|
  | `compra` | + | llegó mercadería (recepción) |
  | `devolucion` | + | el cliente devolvió mercadería |
  | `anulacion` | + | se anuló una boleta mal hecha |
  | `alta` | + | producto nuevo o corrección inicial |
  | `importacion` | + | carga desde planilla |
  | `venta` | − | boleta |
  | `merma` | − | vencido, roto, derramado |
  | `robo` | − | pérdida no explicada |
  | `ajuste` | ± | corrección manual con criterio |
  | `conteo` | ± | diferencia del conteo físico |

- Un cambio de signo inválido se rechaza con 400: una merma no puede sumar stock.
- `documento` queda cuando el movimiento viene de una recepción.

### recepciones / recepcion_lineas
- Una recepción es un documento del proveedor con varias líneas.
- `costo_anterior` y `costo_nuevo` guardan la huella del promedio ponderado, para poder
  explicar por qué cambió el costo: `nuevo = (stock_previo × costo_previo + cantidad ×
  costo_recibido) / (stock_previo + cantidad)`.
- El mismo documento del mismo proveedor no se puede repetir: evita cargar dos veces la
  misma factura.

### conteos / conteo_lineas
- Guarda las tres cifras: `sistema`, `contado` y `diferencia`. Así se puede auditar el
  conteo sin recalcularlo.
- Solo genera movimiento cuando la diferencia no es cero.
- `valor_diferencia` es la diferencia por el costo actual: dice cuánta plata se perdió
  o apareció.

### proveedores
- `plazo_entrega` (días) es la pieza que hace útil el punto de reorden. Sin plazo, el
  sistema igual avisa (usa el stock mínimo), pero el cálculo pierde sentido.

### cierres
- Uno por fecha (`UNIQUE`). Guarda lo que el sistema esperaba por forma de pago, lo
  contado y la diferencia.
- El control del vuelto se hace solo contra el efectivo: el débito no está en la caja.

### usuarios / sesiones
- `pin_hash` + `pin_salt`: PBKDF2-SHA256 con 150.000 iteraciones. El PIN nunca se guarda
  en claro y no hay endpoint que lo devuelva.
- La sesión es un token aleatorio que expira y vive en una tabla, para poder cerrarla
  desde el servidor.

## Fórmulas

**Punto de reorden**

```
demanda_diaria = unidades vendidas en 30 días / 30
reorden        = round(demanda_diaria × plazo_entrega) + stock_minimo
objetivo       = round(demanda_diaria × (plazo_entrega + 15)) + stock_minimo
pedir          = max(0, objetivo − stock)
urgente        = stock ≤ reorden
días_cobertura = stock / demanda_diaria
```

**Utilidad del período**

```
costo_vendido = Σ (venta_lineas.cantidad × venta_lineas.costo_unitario)
margen        = vendido − costo_vendido
margen_pct    = margen / vendido × 100
```

Las líneas sin costo (boletas anteriores a esta versión) se informan aparte: sumarlas al
margen inflaría la ganancia.

**Valor de la bodega**

```
a costo  = Σ (stock × precio_compra)
a venta  = Σ (stock × precio)
```
