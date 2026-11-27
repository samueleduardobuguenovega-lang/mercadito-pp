"""Mercadito P&P — backend FastAPI + SQLite.

Daily-flow POS for a small grocery store: sell, add/edit products,
receive stock, import CSV, minimal daily summary. Built for elderly,
low-tech-affinity staff: the API stays boring and predictable.
"""
from __future__ import annotations

import csv
import glob
import hashlib
import io
import json
import os
import secrets
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

DB_PATH = os.environ.get("DB_PATH", "datos/mercadito.db")
COOKIE = "sesion"
SESSION_DAYS = 30
PBKDF2_ITERS = 150_000
VERSION = 3
# Los respaldos viven junto a la base; en Docker eso es el volumen /datos.
BACKUP_DIR_ENV = os.environ.get("BACKUP_DIR")
RESPALDOS_A_GUARDAR = 40
UMBRAL_STOCK = 5  # valor por defecto de stock_minimo para productos viejos
# Modo demo: para mostrar la app en una clase o feria sin repartir credenciales.
# Entra solo, con un usuario invitado, y bloquea lo que podría romper la demo.
MODO_DEMO = os.environ.get("MODO_DEMO") == "1"


def _dir_respaldos() -> str:
    """Carpeta de respaldos. Se calcula al usarla para seguir a DB_PATH en pruebas."""
    return BACKUP_DIR_ENV or os.path.join(os.path.dirname(DB_PATH) or ".", "respaldos")

app = FastAPI(title="Mercadito P&P", docs_url=None, redoc_url=None)


# ---------------------------------------------------------------- database

@contextmanager
def db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    try:
        yield con
        con.commit()
    finally:
        con.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
  id INTEGER PRIMARY KEY,
  usuario TEXT NOT NULL UNIQUE,
  pin_hash TEXT NOT NULL,
  pin_salt TEXT NOT NULL,
  creado_en TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sesiones (
  token TEXT PRIMARY KEY,
  usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
  expira INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS productos (
  id INTEGER PRIMARY KEY,
  codigo TEXT UNIQUE,
  nombre TEXT NOT NULL,
  precio INTEGER NOT NULL DEFAULT 0,
  stock REAL NOT NULL DEFAULT 0,
  activo INTEGER NOT NULL DEFAULT 1,
  actualizado_en TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS ventas (
  id INTEGER PRIMARY KEY,
  total INTEGER NOT NULL,
  pago TEXT NOT NULL DEFAULT 'efectivo',
  usuario_id INTEGER REFERENCES usuarios(id),
  creado_en TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS venta_lineas (
  id INTEGER PRIMARY KEY,
  venta_id INTEGER NOT NULL REFERENCES ventas(id),
  producto_id INTEGER NOT NULL REFERENCES productos(id),
  nombre TEXT NOT NULL,
  precio INTEGER NOT NULL,
  cantidad REAL NOT NULL,
  costo_unitario REAL
);
CREATE TABLE IF NOT EXISTS movimientos (
  id INTEGER PRIMARY KEY,
  producto_id INTEGER NOT NULL REFERENCES productos(id),
  cantidad REAL NOT NULL,
  motivo TEXT NOT NULL,
  usuario_id INTEGER REFERENCES usuarios(id),
  creado_en TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS proveedores (
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL,
  rut TEXT,
  contacto TEXT,
  telefono TEXT,
  direccion TEXT,
  plazo_pago INTEGER NOT NULL DEFAULT 0,
  plazo_entrega INTEGER NOT NULL DEFAULT 0,
  notas TEXT,
  activo INTEGER NOT NULL DEFAULT 1,
  creado_en TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS recepciones (
  id INTEGER PRIMARY KEY,
  proveedor_id INTEGER,
  documento TEXT,
  fecha TEXT NOT NULL DEFAULT (date('now')),
  unidades REAL NOT NULL DEFAULT 0,
  total_costo REAL NOT NULL DEFAULT 0,
  notas TEXT,
  usuario_id INTEGER,
  creado_en TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS recepcion_lineas (
  id INTEGER PRIMARY KEY,
  recepcion_id INTEGER NOT NULL,
  producto_id INTEGER NOT NULL,
  cantidad REAL NOT NULL,
  costo_unitario REAL NOT NULL DEFAULT 0,
  costo_anterior REAL NOT NULL DEFAULT 0,
  costo_nuevo REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_recepciones_fecha ON recepciones(creado_en);
CREATE INDEX IF NOT EXISTS idx_recepcion_lineas_recepcion ON recepcion_lineas(recepcion_id);
CREATE TABLE IF NOT EXISTS conteos (
  id INTEGER PRIMARY KEY,
  notas TEXT,
  usuario_id INTEGER,
  unidades_sistema REAL NOT NULL DEFAULT 0,
  unidades_contadas REAL NOT NULL DEFAULT 0,
  diferencia REAL NOT NULL DEFAULT 0,
  valor_diferencia REAL NOT NULL DEFAULT 0,
  creado_en TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS conteo_lineas (
  id INTEGER PRIMARY KEY,
  conteo_id INTEGER NOT NULL,
  producto_id INTEGER NOT NULL,
  sistema REAL NOT NULL DEFAULT 0,
  contado REAL NOT NULL DEFAULT 0,
  diferencia REAL NOT NULL DEFAULT 0,
  costo_unitario REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_productos_nombre ON productos(nombre);
CREATE INDEX IF NOT EXISTS idx_proveedores_nombre ON proveedores(nombre);
CREATE INDEX IF NOT EXISTS idx_ventas_fecha ON ventas(creado_en);
"""

def inicializar() -> None:
    with db() as con:
        con.executescript(SCHEMA)
    migrar()


def migrar() -> None:
    """Agrega las columnas nuevas del v3 sin perder lo que ya hay.

    Es idempotente: mira PRAGMA table_info antes de cada ALTER, asi que repetirla
    no rompe nada y una ejecucion a medias se arregla en el siguiente arranque.
    """
    with db() as con:
        columnas = {f["name"] for f in con.execute("PRAGMA table_info(productos)")}
        if "categoria" not in columnas:
            con.execute("ALTER TABLE productos ADD COLUMN categoria TEXT NOT NULL DEFAULT 'General'")
        if "stock_minimo" not in columnas:
            con.execute(f"ALTER TABLE productos ADD COLUMN stock_minimo REAL NOT NULL DEFAULT {UMBRAL_STOCK}")
        # Costo y presentación: sin costo no hay margen ni valorización real del
        # inventario, y sin unidad el cajero no sabe si vende cajas o unidades.
        for columna, tipo in (("precio_compra", "REAL NOT NULL DEFAULT 0"),
                              ("unidad", "TEXT NOT NULL DEFAULT 'und'"),
                              ("descripcion", "TEXT NOT NULL DEFAULT ''")):
            if columna not in columnas:
                con.execute(f"ALTER TABLE productos ADD COLUMN {columna} {tipo}")
        # El kardex guarda con qué costo entró cada movimiento y a qué documento
        # responde (boleta o factura del proveedor).
        columnas_movimientos = {f["name"] for f in con.execute("PRAGMA table_info(movimientos)")}
        for columna, tipo in (("costo_unitario", "REAL NOT NULL DEFAULT 0"),
                              ("documento", "TEXT")):
            if columna not in columnas_movimientos:
                con.execute(f"ALTER TABLE movimientos ADD COLUMN {columna} {tipo}")
        # Proveedores: la base vieja no la tenía. La tabla se crea acá (y no solo en
        # SCHEMA) para que las bases existentes se pongan al día al arrancar.
        con.executescript(f"""
            CREATE TABLE IF NOT EXISTS proveedores (
              id INTEGER PRIMARY KEY,
              nombre TEXT NOT NULL,
              rut TEXT, contacto TEXT, telefono TEXT, direccion TEXT,
              plazo_pago INTEGER NOT NULL DEFAULT 0,
              plazo_entrega INTEGER NOT NULL DEFAULT 0,
              notas TEXT, activo INTEGER NOT NULL DEFAULT 1,
              creado_en TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE INDEX IF NOT EXISTS idx_proveedores_nombre ON proveedores(nombre);
        """)
        for columna, tipo in (("proveedor_id", "INTEGER"), ("sku_proveedor", "TEXT")):
            if columna not in columnas:
                con.execute(f"ALTER TABLE productos ADD COLUMN {columna} {tipo}")
        columnas_linea = {f["name"] for f in con.execute("PRAGMA table_info(venta_lineas)")}
        if "costo_unitario" not in columnas_linea:
            con.execute("ALTER TABLE venta_lineas ADD COLUMN costo_unitario REAL")
        # Recepciones por lote: la mercadería entra con un documento, no suelta.
        con.executescript("""
            CREATE TABLE IF NOT EXISTS recepciones (
              id INTEGER PRIMARY KEY, proveedor_id INTEGER, documento TEXT,
              fecha TEXT NOT NULL DEFAULT (date('now')),
              unidades REAL NOT NULL DEFAULT 0, total_costo REAL NOT NULL DEFAULT 0,
              notas TEXT, usuario_id INTEGER,
              creado_en TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS recepcion_lineas (
              id INTEGER PRIMARY KEY, recepcion_id INTEGER NOT NULL,
              producto_id INTEGER NOT NULL, cantidad REAL NOT NULL,
              costo_unitario REAL NOT NULL DEFAULT 0,
              costo_anterior REAL NOT NULL DEFAULT 0,
              costo_nuevo REAL NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_recepciones_fecha ON recepciones(creado_en);
            CREATE INDEX IF NOT EXISTS idx_recepcion_lineas_recepcion
              ON recepcion_lineas(recepcion_id);
            CREATE TABLE IF NOT EXISTS conteos (
              id INTEGER PRIMARY KEY, notas TEXT, usuario_id INTEGER,
              unidades_sistema REAL NOT NULL DEFAULT 0,
              unidades_contadas REAL NOT NULL DEFAULT 0,
              diferencia REAL NOT NULL DEFAULT 0,
              valor_diferencia REAL NOT NULL DEFAULT 0,
              creado_en TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS conteo_lineas (
              id INTEGER PRIMARY KEY, conteo_id INTEGER NOT NULL,
              producto_id INTEGER NOT NULL,
              sistema REAL NOT NULL DEFAULT 0, contado REAL NOT NULL DEFAULT 0,
              diferencia REAL NOT NULL DEFAULT 0,
              costo_unitario REAL NOT NULL DEFAULT 0
            );
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_lineas_producto ON venta_lineas(producto_id)")
        # Anular una venta no borra la fila: se marca, y los totales la ignoran.
        columnas_ventas = {f["name"] for f in con.execute("PRAGMA table_info(ventas)")}
        if "anulada" not in columnas_ventas:
            con.execute("ALTER TABLE ventas ADD COLUMN anulada INTEGER NOT NULL DEFAULT 0")
        if "anulada_en" not in columnas_ventas:
            con.execute("ALTER TABLE ventas ADD COLUMN anulada_en TEXT")
        con.execute("""CREATE TABLE IF NOT EXISTS cierres (
            id INTEGER PRIMARY KEY,
            fecha TEXT NOT NULL UNIQUE,
            efectivo INTEGER NOT NULL DEFAULT 0,
            debito INTEGER NOT NULL DEFAULT 0,
            transferencia INTEGER NOT NULL DEFAULT 0,
            total INTEGER NOT NULL DEFAULT 0,
            contado INTEGER NOT NULL DEFAULT 0,
            diferencia INTEGER NOT NULL DEFAULT 0,
            usuario_id INTEGER REFERENCES usuarios(id),
            creado_en TEXT NOT NULL DEFAULT (datetime('now'))
        )""")


inicializar()


# ---------------------------------------------------------------- respaldos
#
# El cliente pidio "tener siempre un respaldo en caso de problemas". Se usa la
# API de backup de SQLite (copia consistente incluso con WAL activo) y se guardan
# las ultimas 40 copias al lado de la base, dentro del volumen de Docker.

def crear_respaldo(motivo: str = "manual") -> dict:
    carpeta = _dir_respaldos()
    os.makedirs(carpeta, exist_ok=True)
    motivo = "".join(c for c in motivo if c.isalnum() or c in "-_") or "manual"
    nombre = f"mercadito-{time.strftime('%Y%m%d-%H%M%S')}-{motivo[:20]}.db"
    ruta = os.path.join(carpeta, nombre)
    origen = sqlite3.connect(DB_PATH, timeout=10)
    try:
        destino = sqlite3.connect(ruta)
        try:
            origen.backup(destino)
        finally:
            destino.close()
    finally:
        origen.close()
    _podar_respaldos()
    return {"archivo": nombre, "bytes": os.path.getsize(ruta)}


def _podar_respaldos() -> None:
    archivos = sorted(glob.glob(os.path.join(_dir_respaldos(), "mercadito-*.db")))
    for viejo in archivos[:-RESPALDOS_A_GUARDAR]:
        try:
            os.remove(viejo)
        except OSError:
            pass  # si otro proceso lo tiene tomado, se intenta la proxima vez


def listar_respaldos() -> list[dict]:
    filas = []
    for ruta in sorted(glob.glob(os.path.join(_dir_respaldos(), "mercadito-*.db")), reverse=True):
        st = os.stat(ruta)
        filas.append({
            "archivo": os.path.basename(ruta),
            "bytes": st.st_size,
            "cuando": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        })
    return filas


def respaldo_del_dia() -> None:
    """Crea como maximo un respaldo automatico cada 24 horas."""
    archivos = glob.glob(os.path.join(_dir_respaldos(), "mercadito-*.db"))
    if archivos:
        ultimo = max(os.path.getmtime(a) for a in archivos)
        if time.time() - ultimo < 86400:
            return
    crear_respaldo("diario")


def _ruta_respaldo(nombre: str) -> str:
    nombre = os.path.basename(nombre or "")
    if not nombre.startswith("mercadito-") or not nombre.endswith(".db"):
        raise HTTPException(400, "Nombre de respaldo inválido")
    ruta = os.path.join(_dir_respaldos(), nombre)
    if not os.path.isfile(ruta):
        raise HTTPException(404, "Ese respaldo no existe")
    return ruta


# ---------------------------------------------------------------- helpers

def hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), PBKDF2_ITERS).hex()


def usuario_demo() -> dict:
    """Crea (una sola vez) el usuario invitado que usa el modo demo."""
    with db() as con:
        fila = con.execute("SELECT id, usuario FROM usuarios WHERE usuario = 'invitado'").fetchone()
        if fila:
            return dict(fila)
        salt = secrets.token_hex(16)
        # La clave no se entrega a nadie: en demo no hay login, solo este usuario fijo.
        cur = con.execute(
            "INSERT INTO usuarios (usuario, pin_hash, pin_salt) VALUES ('invitado', ?, ?)",
            (hash_pin(secrets.token_hex(16), salt), salt),
        )
        return {"id": cur.lastrowid, "usuario": "invitado"}


def sesion_actual(request: Request) -> Optional[dict]:
    token = request.cookies.get(COOKIE)
    if not token:
        if MODO_DEMO:
            return {"token": "demo", **usuario_demo()}
        return None
    with db() as con:
        row = con.execute(
            """SELECT s.token, u.id, u.usuario FROM sesiones s
               JOIN usuarios u ON u.id = s.usuario_id
               WHERE s.token = ? AND s.expira > ?""",
            (token, int(time.time())),
        ).fetchone()
    return dict(row) if row else None


def requiere(sesion: Optional[dict]) -> dict:
    if not sesion:
        raise HTTPException(401, "Inicia sesión")
    return sesion


def limpiar_sesiones() -> None:
    with db() as con:
        con.execute("DELETE FROM sesiones WHERE expira <= ?", (int(time.time()),))


def _proveedor_valido(con, proveedor_id: Optional[int]) -> Optional[int]:
    """Devuelve el id si el proveedor existe; None lo desasocia.

    Se acepta un proveedor dado de baja a propósito: un producto viejo sigue
    apuntando a quien se lo vendió, y editar ese producto no debe borrarle ese
    dato. La pantalla solo ofrece los activos para elegir.
    """
    if not proveedor_id:
        return None
    fila = con.execute("SELECT id FROM proveedores WHERE id = ?",
                       (proveedor_id,)).fetchone()
    if not fila:
        raise HTTPException(400, "Ese proveedor no existe")
    return fila["id"]


# ---------------------------------------------------------------- models

class InstalarIn(BaseModel):
    usuario: str = Field(min_length=3, max_length=40)
    pin: str = Field(min_length=4, max_length=8, pattern=r"\d+")


class LoginIn(BaseModel):
    usuario: str
    pin: str


class ProductoIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=120)
    precio: int = Field(ge=0)
    stock: float = Field(ge=0, default=0)
    codigo: Optional[str] = Field(default=None, max_length=64)
    categoria: Optional[str] = Field(default=None, max_length=60)
    stock_minimo: Optional[float] = Field(default=None, ge=0)
    precio_compra: int = Field(ge=0, default=0)          # lo que cuesta comprarlo
    unidad: Optional[str] = Field(default=None, max_length=20)
    descripcion: Optional[str] = Field(default=None, max_length=200)
    proveedor_id: Optional[int] = Field(default=None, ge=1)
    sku_proveedor: Optional[str] = Field(default=None, max_length=60)


class ProductoParche(BaseModel):
    """Cambios sueltos desde la tabla editable del ranking de inventario."""
    nombre: Optional[str] = Field(default=None, min_length=1, max_length=120)
    precio: Optional[int] = Field(default=None, ge=0)
    stock: Optional[float] = Field(default=None, ge=0)
    codigo: Optional[str] = Field(default=None, max_length=64)
    categoria: Optional[str] = Field(default=None, max_length=60)
    stock_minimo: Optional[float] = Field(default=None, ge=0)
    precio_compra: Optional[int] = Field(default=None, ge=0)
    unidad: Optional[str] = Field(default=None, max_length=20)
    descripcion: Optional[str] = Field(default=None, max_length=200)
    proveedor_id: Optional[int] = Field(default=None, ge=0)   # 0 = quitar proveedor
    sku_proveedor: Optional[str] = Field(default=None, max_length=60)


class ProveedorIn(BaseModel):
    """Ficha del proveedor: es una entidad, no un texto suelto en el producto."""
    nombre: str = Field(min_length=1, max_length=80)
    rut: Optional[str] = Field(default=None, max_length=20)
    contacto: Optional[str] = Field(default=None, max_length=80)
    telefono: Optional[str] = Field(default=None, max_length=40)
    direccion: Optional[str] = Field(default=None, max_length=120)
    plazo_pago: int = Field(ge=0, le=365, default=0)      # días para pagarle
    plazo_entrega: int = Field(ge=0, le=365, default=0)   # días que tarda en traer
    notas: Optional[str] = Field(default=None, max_length=300)
    activo: bool = True


class LineaRecepcionIn(BaseModel):
    producto_id: int
    cantidad: float = Field(gt=0)
    costo_unitario: int = Field(ge=0, default=0)   # 0 = no re-calcular el costo


class RecepcionIn(BaseModel):
    """Una entrada de mercadería es un documento con varias líneas, no un ajuste
    suelto por producto: así se puede revisar la factura del proveedor después."""
    proveedor_id: Optional[int] = Field(default=None, ge=1)
    documento: Optional[str] = Field(default=None, max_length=60)
    fecha: Optional[str] = Field(default=None, max_length=10)
    notas: Optional[str] = Field(default=None, max_length=300)
    items: list[LineaRecepcionIn]


class LineaConteoIn(BaseModel):
    producto_id: int
    contado: float = Field(ge=0)


class ConteoIn(BaseModel):
    """Conteo físico: el dueño cuenta lo que hay y el sistema registra la diferencia
    como un movimiento, no como una edición silenciosa del stock."""
    notas: Optional[str] = Field(default=None, max_length=300)
    items: list[LineaConteoIn]


class RestaurarIn(BaseModel):
    archivo: str


class VentaIn(BaseModel):
    items: list[dict]
    pago: str = "efectivo"


class CierreIn(BaseModel):
    fecha: str = ""          # vacío = hoy
    contado: int = Field(default=0, ge=0)   # plata que hay de verdad en la caja


class MovimientoIn(BaseModel):
    producto_id: int
    cantidad: float
    motivo: str = "recepcion"


# ---------------------------------------------------------------- auth

@app.post("/api/diagnostico")
def diagnostico(datos: dict) -> dict:
    """Registra cómo ve el navegador del visitante la app. Sirve para calibrar
    tamaños cuando alguien reporta que se ve enorme o diminuto en su teléfono."""
    campos = ("w", "h", "dpr", "root", "escala", "zoom", "ua")
    limpio = {k: str(datos.get(k, ""))[:120] for k in campos}
    print("DIAGNOSTICO", json.dumps(limpio, ensure_ascii=False), flush=True)
    return {"ok": True}


@app.get("/api/estado")
def estado() -> dict:
    with db() as con:
        hay = con.execute("SELECT COUNT(*) n FROM usuarios").fetchone()["n"]
    return {"primera_vez": hay == 0, "version": VERSION, "modo_demo": MODO_DEMO}


@app.post("/api/instalar")
def instalar(body: InstalarIn, response: Response) -> dict:
    if MODO_DEMO:
        raise HTTPException(403, "El modo demo no crea usuarios")
    with db() as con:
        hay = con.execute("SELECT COUNT(*) n FROM usuarios").fetchone()["n"]
        if hay:
            raise HTTPException(403, "El sistema ya está instalado")
        salt = secrets.token_hex(16)
        cur = con.execute(
            "INSERT INTO usuarios (usuario, pin_hash, pin_salt) VALUES (?, ?, ?)",
            (body.usuario.strip(), hash_pin(body.pin, salt), salt),
        )
        uid = cur.lastrowid
    return _iniciar_sesion(uid, response)


def _iniciar_sesion(uid: int, response: Response) -> dict:
    token = secrets.token_urlsafe(32)
    expira = int(time.time()) + SESSION_DAYS * 86400
    with db() as con:
        con.execute("INSERT INTO sesiones (token, usuario_id, expira) VALUES (?, ?, ?)", (token, uid, expira))
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=SESSION_DAYS * 86400)
    with db() as con:
        u = con.execute("SELECT id, usuario FROM usuarios WHERE id = ?", (uid,)).fetchone()
    return {"ok": True, "usuario": u["usuario"]}


@app.post("/api/login")
def login(body: LoginIn, response: Response) -> dict:
    limpiar_sesiones()
    with db() as con:
        u = con.execute("SELECT * FROM usuarios WHERE usuario = ?", (body.usuario.strip(),)).fetchone()
    if not u or not secrets.compare_digest(hash_pin(body.pin, u["pin_salt"]), u["pin_hash"]):
        raise HTTPException(401, "Usuario o clave incorrecta")
    return _iniciar_sesion(u["id"], response)


@app.post("/api/logout")
def logout(request: Request, response: Response) -> dict:
    token = request.cookies.get(COOKIE)
    if token:
        with db() as con:
            con.execute("DELETE FROM sesiones WHERE token = ?", (token,))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/yo")
def yo(sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    return {"usuario": sesion["usuario"]}


# ---------------------------------------------------------------- productos

@app.get("/api/productos")
def listar_productos(buscar: str = "", solo_activos: bool = True,
                     sesion: Optional[dict] = Depends(sesion_actual)) -> list[dict]:
    requiere(sesion)
    q = f"%{buscar.strip().lower()}%"
    with db() as con:
        rows = con.execute(
            """SELECT * FROM productos
               WHERE activo = ? AND (LOWER(nombre) LIKE ? OR COALESCE(codigo,'') LIKE ?)
               ORDER BY nombre LIMIT 500""",
            (1 if solo_activos else 0, q, q),
        ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/productos")
def crear_producto(body: ProductoIn, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    nombre = body.nombre.strip()
    if not nombre:
        raise HTTPException(400, "El nombre es obligatorio")
    with db() as con:
        codigo = body.codigo.strip() if body.codigo else None
        if codigo:
            dup = con.execute("SELECT id FROM productos WHERE codigo = ?", (codigo,)).fetchone()
            if dup:
                raise HTTPException(409, "Ya existe un producto con ese código")
        categoria = (body.categoria or "General").strip() or "General"
        minimo = body.stock_minimo if body.stock_minimo is not None else UMBRAL_STOCK
        unidad = (body.unidad or "und").strip()[:20] or "und"
        descripcion = (body.descripcion or "").strip()[:200]
        cur = con.execute(
            """INSERT INTO productos (nombre, precio, stock, codigo, categoria, stock_minimo,
                                      precio_compra, unidad, descripcion, proveedor_id, sku_proveedor)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (nombre, body.precio, body.stock, codigo, categoria, minimo,
             body.precio_compra, unidad, descripcion, _proveedor_valido(con, body.proveedor_id),
             (body.sku_proveedor or "").strip() or None),
        )
        pid = cur.lastrowid
        con.execute(
            """INSERT INTO movimientos (producto_id, cantidad, motivo, usuario_id, costo_unitario)
               VALUES (?, ?, 'alta', ?, ?)""",
            (pid, body.stock, sesion["id"], body.precio_compra),
        )
        row = con.execute("SELECT * FROM productos WHERE id = ?", (pid,)).fetchone()
    return dict(row)


@app.put("/api/productos/{pid}")
def editar_producto(pid: int, body: ProductoIn,
                    sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    with db() as con:
        row = con.execute("SELECT * FROM productos WHERE id = ?", (pid,)).fetchone()
        if not row or not row["activo"]:
            raise HTTPException(404, "Producto no encontrado")
        unidad = (body.unidad or row["unidad"] or "und").strip()[:20] or "und"
        descripcion = (body.descripcion if body.descripcion is not None
                       else row["descripcion"] or "").strip()[:200]
        con.execute(
            """UPDATE productos SET nombre = ?, precio = ?, codigo = ?,
               categoria = COALESCE(?, categoria), stock_minimo = COALESCE(?, stock_minimo),
               precio_compra = ?, unidad = ?, descripcion = ?,
               proveedor_id = ?, sku_proveedor = ?,
               actualizado_en = datetime('now') WHERE id = ?""",
            (body.nombre.strip(), body.precio, body.codigo.strip() if body.codigo else None,
             (body.categoria or "").strip() or None, body.stock_minimo,
             body.precio_compra, unidad, descripcion,
             _proveedor_valido(con, body.proveedor_id),
             (body.sku_proveedor or "").strip() or None, pid),
        )
        delta = body.stock - row["stock"]
        if delta:
            con.execute("UPDATE productos SET stock = ? WHERE id = ?", (body.stock, pid))
            con.execute(
                """INSERT INTO movimientos (producto_id, cantidad, motivo, usuario_id, costo_unitario)
                   VALUES (?, ?, 'ajuste', ?, ?)""",
                (pid, delta, sesion["id"], body.precio_compra),
            )
        row = con.execute("SELECT * FROM productos WHERE id = ?", (pid,)).fetchone()
    return dict(row)


@app.delete("/api/productos/{pid}")
def borrar_producto(pid: int, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    with db() as con:
        row = con.execute("SELECT id FROM productos WHERE id = ? AND activo = 1", (pid,)).fetchone()
        if not row:
            raise HTTPException(404, "Producto no encontrado")
        con.execute("UPDATE productos SET activo = 0 WHERE id = ?", (pid,))
    return {"ok": True}


@app.patch("/api/productos/{pid}")
def editar_rapido(pid: int, body: ProductoParche,
                  sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Cambios sueltos desde la tabla de inventario: precio, stock, minimo, categoria."""
    requiere(sesion)
    with db() as con:
        row = con.execute("SELECT * FROM productos WHERE id = ? AND activo = 1", (pid,)).fetchone()
        if not row:
            raise HTTPException(404, "Producto no encontrado")
        nombre = body.nombre.strip() if body.nombre is not None else row["nombre"]
        precio = body.precio if body.precio is not None else row["precio"]
        stock = body.stock if body.stock is not None else row["stock"]
        codigo = row["codigo"] if body.codigo is None else (body.codigo.strip() or None)
        categoria = row["categoria"] if body.categoria is None else ((body.categoria.strip() or "General"))
        minimo = body.stock_minimo if body.stock_minimo is not None else row["stock_minimo"]
        costo = body.precio_compra if body.precio_compra is not None else row["precio_compra"]
        unidad = row["unidad"] if body.unidad is None else ((body.unidad.strip() or "und")[:20])
        descripcion = row["descripcion"] if body.descripcion is None else body.descripcion.strip()[:200]
        proveedor_id = (row["proveedor_id"] if body.proveedor_id is None
                        else _proveedor_valido(con, body.proveedor_id))
        sku = row["sku_proveedor"] if body.sku_proveedor is None else (body.sku_proveedor.strip() or None)
        if codigo and codigo != row["codigo"]:
            dup = con.execute("SELECT id FROM productos WHERE codigo = ? AND id <> ?", (codigo, pid)).fetchone()
            if dup:
                raise HTTPException(409, "Ya existe un producto con ese código")
        con.execute(
            """UPDATE productos SET nombre = ?, precio = ?, stock = ?, codigo = ?, categoria = ?,
               stock_minimo = ?, precio_compra = ?, unidad = ?, descripcion = ?,
               proveedor_id = ?, sku_proveedor = ?,
               actualizado_en = datetime('now') WHERE id = ?""",
            (nombre, precio, stock, codigo, categoria, minimo, costo, unidad, descripcion,
             proveedor_id, sku, pid),
        )
        if stock != row["stock"]:
            con.execute(
                """INSERT INTO movimientos (producto_id, cantidad, motivo, usuario_id, costo_unitario)
                   VALUES (?, ?, 'ajuste', ?, ?)""",
                (pid, stock - row["stock"], sesion["id"], costo),
            )
        row = con.execute("SELECT * FROM productos WHERE id = ?", (pid,)).fetchone()
    return dict(row)


# ---------------------------------------------------------------- proveedores

def _proveedor_dict(con, fila) -> dict:
    d = dict(fila)
    cuenta = con.execute(
        """SELECT COUNT(*) n, COALESCE(SUM(precio_compra * stock), 0) valor
           FROM productos WHERE proveedor_id = ? AND activo = 1""", (d["id"],)).fetchone()
    d["productos"] = cuenta["n"]
    d["valor_costo"] = round(cuenta["valor"] or 0)
    return d


@app.get("/api/proveedores")
def listar_proveedores(buscar: str = "", incluir_bajas: bool = False,
                       sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    q = f"%{buscar.strip().lower()}%"
    filtro_baja = "" if incluir_bajas else "AND activo = 1"
    with db() as con:
        filas = con.execute(
            f"""SELECT * FROM proveedores
                WHERE (LOWER(nombre) LIKE ? OR COALESCE(rut, '') LIKE ? OR COALESCE(contacto, '') LIKE ?)
                {filtro_baja}
                ORDER BY activo DESC, nombre""", (q, q, q)).fetchall()
        proveedores = [_proveedor_dict(con, f) for f in filas]
    return {"proveedores": proveedores}


@app.post("/api/proveedores")
def crear_proveedor(body: ProveedorIn, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    nombre = body.nombre.strip()[:80]
    with db() as con:
        dup = con.execute("SELECT id FROM proveedores WHERE LOWER(nombre) = LOWER(?)",
                          (nombre,)).fetchone()
        if dup:
            raise HTTPException(409, "Ya existe un proveedor con ese nombre")
        cur = con.execute(
            """INSERT INTO proveedores (nombre, rut, contacto, telefono, direccion,
                                        plazo_pago, plazo_entrega, notas, activo)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (nombre, (body.rut or "").strip() or None, (body.contacto or "").strip() or None,
             (body.telefono or "").strip() or None, (body.direccion or "").strip() or None,
             body.plazo_pago, body.plazo_entrega, (body.notas or "").strip() or None,
             1 if body.activo else 0),
        )
        fila = con.execute("SELECT * FROM proveedores WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _proveedor_dict(con, fila)


@app.put("/api/proveedores/{pid}")
def editar_proveedor(pid: int, body: ProveedorIn,
                     sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    nombre = body.nombre.strip()[:80]
    with db() as con:
        fila = con.execute("SELECT * FROM proveedores WHERE id = ?", (pid,)).fetchone()
        if not fila:
            raise HTTPException(404, "Proveedor no encontrado")
        dup = con.execute("SELECT id FROM proveedores WHERE LOWER(nombre) = LOWER(?) AND id <> ?",
                          (nombre, pid)).fetchone()
        if dup:
            raise HTTPException(409, "Ya existe un proveedor con ese nombre")
        con.execute(
            """UPDATE proveedores SET nombre = ?, rut = ?, contacto = ?, telefono = ?,
               direccion = ?, plazo_pago = ?, plazo_entrega = ?, notas = ?, activo = ?
               WHERE id = ?""",
            (nombre, (body.rut or "").strip() or None, (body.contacto or "").strip() or None,
             (body.telefono or "").strip() or None, (body.direccion or "").strip() or None,
             body.plazo_pago, body.plazo_entrega, (body.notas or "").strip() or None,
             1 if body.activo else 0, pid),
        )
        fila = con.execute("SELECT * FROM proveedores WHERE id = ?", (pid,)).fetchone()
        return _proveedor_dict(con, fila)


@app.delete("/api/proveedores/{pid}")
def borrar_proveedor(pid: int, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Con productos asociados no se borra: se da de baja y los productos conservan
    su historial de compra. Borrarlo dejaría productos huérfanos sin explicación."""
    requiere(sesion)
    with db() as con:
        fila = con.execute("SELECT * FROM proveedores WHERE id = ?", (pid,)).fetchone()
        if not fila:
            raise HTTPException(404, "Proveedor no encontrado")
        n = con.execute("SELECT COUNT(*) n FROM productos WHERE proveedor_id = ? AND activo = 1",
                        (pid,)).fetchone()["n"]
        if n:
            con.execute("UPDATE proveedores SET activo = 0 WHERE id = ?", (pid,))
            return {"ok": True, "desactivado": True, "productos": n}
        con.execute("DELETE FROM proveedores WHERE id = ?", (pid,))
    return {"ok": True, "desactivado": False, "productos": 0}


@app.get("/api/proveedores/{pid}/productos")
def productos_de_proveedor(pid: int, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    with db() as con:
        prov = con.execute("SELECT * FROM proveedores WHERE id = ?", (pid,)).fetchone()
        if not prov:
            raise HTTPException(404, "Proveedor no encontrado")
        filas = con.execute(
            """SELECT id, nombre, codigo, sku_proveedor, precio, precio_compra, unidad,
                      stock, categoria, stock_minimo,
                      ROUND(precio_compra * stock) valor
               FROM productos WHERE proveedor_id = ? AND activo = 1
               ORDER BY nombre""", (pid,)).fetchall()
        proveedor = _proveedor_dict(con, prov)
    return {"proveedor": proveedor, "productos": [dict(f) for f in filas]}


# Motivos del kardex: el catálogo es cerrado. Con motivos libres el informe deja de
# servir para separar lo que fue compra de lo que fue pérdida, que es justo lo que
# el dueño necesita saber. signo: +1 entra, -1 sale, 0 puede ir para cualquier lado.
MOTIVOS = {
    "compra": ("Compra a proveedor", 1),
    "devolucion": ("Devolución de cliente", 1),
    "anulacion": ("Anulación de venta", 1),
    "alta": ("Alta de producto", 1),
    "importacion": ("Importación de planilla", 1),
    "venta": ("Venta", -1),
    "merma": ("Merma o vencimiento", -1),
    "robo": ("Robo o pérdida", -1),
    "ajuste": ("Ajuste manual", 0),
    "conteo": ("Conteo físico", 0),
}


# ---------------------------------------------------------------- recepciones

def _costo_promedio(stock_actual, costo_actual, cantidad, costo_compra) -> float:
    """Promedio ponderado: mezcla lo que ya había con lo que acaba de entrar.

    Con stock en cero (o negativo) el costo pasa a ser directamente el de la compra:
    promediar contra un negativo inventaría un costo que nunca se pagó.
    """
    if costo_compra <= 0:
        return float(costo_actual or 0)
    base = max(float(stock_actual or 0), 0.0)
    if base == 0 or (costo_actual or 0) <= 0:
        # Costo anterior desconocido: promediar contra un cero inventaría un costo
        # más bajo que el real. Lo que queda en bodega se estima al precio que
        # acaba de pagar el dueño, no a cero.
        return float(costo_compra)
    return float(round((base * float(costo_actual or 0) + cantidad * costo_compra) / (base + cantidad)))


def _detalle_recepcion(con, rid: int) -> dict:
    fila = con.execute(
        """SELECT r.*, pr.nombre AS proveedor, u.usuario
           FROM recepciones r
           LEFT JOIN proveedores pr ON pr.id = r.proveedor_id
           LEFT JOIN usuarios u ON u.id = r.usuario_id
           WHERE r.id = ?""", (rid,)).fetchone()
    if not fila:
        raise HTTPException(404, "Recepción no encontrada")
    d = dict(fila)
    d["lineas"] = [dict(x) for x in con.execute(
        """SELECT l.*, p.nombre AS producto, p.unidad
           FROM recepcion_lineas l JOIN productos p ON p.id = l.producto_id
           WHERE l.recepcion_id = ? ORDER BY l.id""", (rid,)).fetchall()]
    return d


@app.post("/api/recepciones")
def crear_recepcion(body: RecepcionIn, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Entra mercadería con su documento: por cada línea sube el stock, deja el
    movimiento "compra" con su costo y recalcula el costo promedio del producto."""
    requiere(sesion)
    if not body.items:
        raise HTTPException(400, "La recepción no tiene productos")
    documento = (body.documento or "").strip() or None
    with db() as con:
        proveedor_id = _proveedor_valido(con, body.proveedor_id)
        if documento and proveedor_id:
            repetido = con.execute(
                """SELECT id FROM recepciones
                   WHERE proveedor_id = ? AND LOWER(documento) = LOWER(?)""",
                (proveedor_id, documento)).fetchone()
            if repetido:
                raise HTTPException(409, "Ese documento ya se recibió de este proveedor")
        # Si el mismo producto viene en dos líneas, se suman: una sola línea por producto.
        lineas: dict[int, dict] = {}
        for item in body.items:
            p = con.execute("SELECT * FROM productos WHERE id = ? AND activo = 1",
                            (item.producto_id,)).fetchone()
            if not p:
                raise HTTPException(404, "Producto no encontrado en la recepción")
            actual = lineas.get(item.producto_id)
            if actual:
                total = actual["cantidad"] + item.cantidad
                actual["costo_unitario"] = round(
                    (actual["cantidad"] * actual["costo_unitario"]
                     + item.cantidad * item.costo_unitario) / total) if total else 0
                actual["cantidad"] = total
            else:
                lineas[item.producto_id] = {"producto": p, "cantidad": item.cantidad,
                                            "costo_unitario": item.costo_unitario}
        unidades = sum(l["cantidad"] for l in lineas.values())
        total_costo = round(sum(l["cantidad"] * l["costo_unitario"] for l in lineas.values()))
        cur = con.execute(
            """INSERT INTO recepciones (proveedor_id, documento, fecha, unidades,
                                        total_costo, notas, usuario_id)
               VALUES (?, ?, COALESCE(?, date('now')), ?, ?, ?, ?)""",
            (proveedor_id, documento, (body.fecha or "").strip() or None, unidades,
             total_costo, (body.notas or "").strip() or None, sesion["id"]),
        )
        rid = cur.lastrowid
        resumen = []
        for linea in lineas.values():
            p = linea["producto"]
            cantidad, costo = linea["cantidad"], linea["costo_unitario"]
            stock_nuevo = float(p["stock"]) + cantidad
            costo_anterior = float(p["precio_compra"] or 0)
            costo_nuevo = _costo_promedio(p["stock"], costo_anterior, cantidad, costo)
            con.execute(
                """UPDATE productos SET stock = ?, precio_compra = ?,
                   proveedor_id = COALESCE(?, proveedor_id),
                   actualizado_en = datetime('now') WHERE id = ?""",
                (stock_nuevo, costo_nuevo, proveedor_id, p["id"]),
            )
            con.execute(
                """INSERT INTO movimientos (producto_id, cantidad, motivo, usuario_id,
                                            costo_unitario, documento)
                   VALUES (?, ?, 'compra', ?, ?, ?)""",
                (p["id"], cantidad, sesion["id"], costo, documento),
            )
            con.execute(
                """INSERT INTO recepcion_lineas (recepcion_id, producto_id, cantidad,
                                                 costo_unitario, costo_anterior, costo_nuevo)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (rid, p["id"], cantidad, costo, costo_anterior, costo_nuevo),
            )
            resumen.append({"producto_id": p["id"], "producto": p["nombre"],
                            "cantidad": cantidad, "costo_anterior": costo_anterior,
                            "costo_nuevo": costo_nuevo, "stock": stock_nuevo})
        detalle = _detalle_recepcion(con, rid)
    return {"ok": True, "recepcion": detalle, "productos": resumen}


@app.get("/api/recepciones")
def listar_recepciones(limit: int = 30, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    with db() as con:
        filas = con.execute(
            """SELECT r.*, pr.nombre AS proveedor, u.usuario,
                      (SELECT COUNT(*) FROM recepcion_lineas l WHERE l.recepcion_id = r.id) AS lineas
               FROM recepciones r
               LEFT JOIN proveedores pr ON pr.id = r.proveedor_id
               LEFT JOIN usuarios u ON u.id = r.usuario_id
               ORDER BY r.id DESC LIMIT ?""", (min(max(limit, 1), 200),)).fetchall()
    return {"recepciones": [dict(f) for f in filas]}


@app.get("/api/recepciones/{rid}")
def ver_recepcion(rid: int, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    with db() as con:
        return _detalle_recepcion(con, rid)


# ---------------------------------------------------------------- conteo físico

@app.get("/api/motivos")
def listar_motivos(sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    return {"motivos": [{"codigo": k, "nombre": v[0], "signo": v[1]}
                        for k, v in MOTIVOS.items()]}


@app.post("/api/conteos")
def crear_conteo(body: ConteoIn, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """El dueño cuenta lo que hay: el sistema guarda la diferencia con su costo y
    deja el movimiento "conteo". Así el faltante queda explicado y valorizado."""
    requiere(sesion)
    if not body.items:
        raise HTTPException(400, "El conteo no tiene productos")
    with db() as con:
        sistema = contado = diferencia = valor = 0.0
        filas = []
        for item in body.items:
            p = con.execute("SELECT * FROM productos WHERE id = ? AND activo = 1",
                            (item.producto_id,)).fetchone()
            if not p:
                raise HTTPException(404, "Producto no encontrado en el conteo")
            diff = float(item.contado) - float(p["stock"])
            costo = float(p["precio_compra"] or 0)
            sistema += float(p["stock"])
            contado += float(item.contado)
            diferencia += diff
            valor += diff * costo
            filas.append((p, float(item.contado), diff, costo))
        cur = con.execute(
            """INSERT INTO conteos (notas, usuario_id, unidades_sistema, unidades_contadas,
                                    diferencia, valor_diferencia)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ((body.notas or "").strip() or None, sesion["id"], sistema, contado,
             diferencia, round(valor)),
        )
        cid = cur.lastrowid
        resultado = []
        for p, cantidad_contada, diff, costo in filas:
            con.execute(
                """INSERT INTO conteo_lineas (conteo_id, producto_id, sistema, contado,
                                              diferencia, costo_unitario)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (cid, p["id"], p["stock"], cantidad_contada, diff, costo),
            )
            if diff:
                con.execute(
                    "UPDATE productos SET stock = ?, actualizado_en = datetime('now') WHERE id = ?",
                    (cantidad_contada, p["id"]),
                )
                con.execute(
                    """INSERT INTO movimientos (producto_id, cantidad, motivo, usuario_id,
                                                costo_unitario)
                       VALUES (?, ?, 'conteo', ?, ?)""",
                    (p["id"], diff, sesion["id"], costo),
                )
            resultado.append({"producto_id": p["id"], "producto": p["nombre"],
                              "sistema": float(p["stock"]), "contado": cantidad_contada,
                              "diferencia": diff, "costo_unitario": costo,
                              "valor": round(diff * costo)})
    return {"ok": True, "id": cid, "unidades_sistema": sistema, "unidades_contadas": contado,
            "diferencia": diferencia, "valor_diferencia": round(valor),
            "productos": resultado}


@app.get("/api/conteos")
def listar_conteos(limit: int = 20, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    with db() as con:
        filas = con.execute(
            """SELECT c.*, u.usuario,
                      (SELECT COUNT(*) FROM conteo_lineas l WHERE l.conteo_id = c.id) AS lineas,
                      (SELECT COUNT(*) FROM conteo_lineas l
                        WHERE l.conteo_id = c.id AND l.diferencia <> 0) AS con_diferencia
               FROM conteos c LEFT JOIN usuarios u ON u.id = c.usuario_id
               ORDER BY c.id DESC LIMIT ?""", (min(max(limit, 1), 100),)).fetchall()
    return {"conteos": [dict(f) for f in filas]}


# ---------------------------------------------------------------- reposición

@app.get("/api/reponer")
def reponer(dias: int = 30, cobertura: int = 15,
            sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Punto de reorden: cuándo pedir y cuánto.

    La fórmula es la que usan las empresas: demanda diaria por el plazo de entrega
    del proveedor, más el colchón que el dueño ya definió como stock mínimo.
    Pedir se calcula para cubrir el plazo más una cobertura de venta normal.
    """
    requiere(sesion)
    dias = min(max(dias, 1), 365)
    cobertura = min(max(cobertura, 1), 180)
    with db() as con:
        productos = con.execute(
            """SELECT p.id, p.nombre, p.stock, p.stock_minimo, p.precio_compra, p.unidad,
                      pr.nombre AS proveedor, COALESCE(pr.plazo_entrega, 0) AS plazo
               FROM productos p LEFT JOIN proveedores pr ON pr.id = p.proveedor_id
               WHERE p.activo = 1""").fetchall()
        ventas = {r["producto_id"]: r["q"] for r in con.execute(
            """SELECT l.producto_id, COALESCE(SUM(l.cantidad), 0) q
               FROM venta_lineas l JOIN ventas v ON v.id = l.venta_id
               WHERE v.anulada = 0 AND date(v.creado_en) >= date('now', ?)
               GROUP BY l.producto_id""", (f"-{dias} days",)).fetchall()}
    filas = []
    for p in productos:
        vendido = float(ventas.get(p["id"], 0))
        diaria = vendido / dias
        colchon = float(p["stock_minimo"] or 0)
        plazo = float(p["plazo"] or 0)
        rop = round(diaria * plazo) + colchon
        objetivo = round(diaria * (plazo + cobertura)) + colchon
        pedir = max(0, objetivo - float(p["stock"]))
        # Solo interesa lo que hay que pedir: sin ventas ni colchón no se repone.
        if pedir <= 0 or rop <= 0:
            continue
        cobertura_dias = round(float(p["stock"]) / diaria) if diaria > 0 else None
        filas.append({
            "id": p["id"], "nombre": p["nombre"], "stock": float(p["stock"]),
            "stock_minimo": colchon, "venta_diaria": round(diaria, 2),
            "vendido": vendido, "plazo": int(plazo), "rop": rop, "objetivo": objetivo,
            "pedir": pedir, "dias": cobertura_dias, "proveedor": p["proveedor"],
            "costo_reposicion": round(pedir * float(p["precio_compra"] or 0)),
            "unidad": p["unidad"] or "und",
            # Urgente = ya está bajo el punto de reorden.
            "urgente": float(p["stock"]) <= rop,
        })
    filas.sort(key=lambda f: (not f["urgente"], f["dias"] if f["dias"] is not None else 999))
    return {
        "dias": dias, "cobertura": cobertura,
        "urgentes": sum(1 for f in filas if f["urgente"]),
        "costo_total": sum(f["costo_reposicion"] for f in filas),
        "productos": filas,
    }


# ---------------------------------------------------------------- ventas

@app.post("/api/ventas")
def vender(body: VentaIn, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    if not body.items:
        raise HTTPException(400, "Venta sin productos")
    if body.pago not in ("efectivo", "debito", "transferencia"):
        raise HTTPException(400, "Pago inválido")
    with db() as con:
        total = 0
        lineas = []
        for it in body.items:
            pid, cant = int(it.get("producto_id", 0)), float(it.get("cantidad", 0))
            if cant <= 0:
                raise HTTPException(400, "Cantidad inválida")
            p = con.execute("SELECT * FROM productos WHERE id = ? AND activo = 1", (pid,)).fetchone()
            if not p:
                raise HTTPException(404, f"Producto {pid} no encontrado")
            if p["stock"] < cant:
                raise HTTPException(409, f"Stock insuficiente de {p['nombre']}")
            total += round(p["precio"] * cant)
            # El costo se congela al momento de vender: si después sube la compra,
            # la utilidad de esta boleta no cambia.
            lineas.append((p["nombre"], p["precio"], cant, pid, float(p["precio_compra"] or 0)))
        cur = con.execute(
            "INSERT INTO ventas (total, pago, usuario_id) VALUES (?, ?, ?)", (total, body.pago, sesion["id"])
        )
        vid = cur.lastrowid
        for nombre, precio, cant, pid, costo in lineas:
            con.execute(
                """INSERT INTO venta_lineas (venta_id, producto_id, nombre, precio, cantidad,
                                             costo_unitario)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (vid, pid, nombre, precio, cant, costo),
            )
            con.execute(
                "UPDATE productos SET stock = stock - ?, actualizado_en = datetime('now') WHERE id = ?",
                (cant, pid),
            )
            con.execute(
                "INSERT INTO movimientos (producto_id, cantidad, motivo, usuario_id) VALUES (?, ?, 'venta', ?)",
                (pid, -cant, sesion["id"]),
            )
    return {"ok": True, "venta_id": vid, "total": total}


@app.get("/api/ventas")
def listar_ventas(dias: int = 7, sesion: Optional[dict] = Depends(sesion_actual)) -> list[dict]:
    requiere(sesion)
    with db() as con:
        rows = con.execute(
            """SELECT v.id, v.total, v.pago, v.creado_en, v.anulada, v.anulada_en, COUNT(l.id) n_items
               FROM ventas v JOIN venta_lineas l ON l.venta_id = v.id
               WHERE v.creado_en >= datetime('now', ?)
               GROUP BY v.id ORDER BY v.id DESC LIMIT 200""",
            (f"-{max(1, min(dias, 90))} days",),
        ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/ventas/{vid}/anular")
def anular_venta(vid: int, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Deshace una venta mal hecha: devuelve el stock y la saca de los totales.

    No se borra la fila: queda marcada para que el historial muestre qué pasó y
    quién lo anuló, y para que los informes no la cuenten.
    """
    requiere(sesion)
    with db() as con:
        v = con.execute("SELECT id, total, anulada FROM ventas WHERE id = ?", (vid,)).fetchone()
        if not v:
            raise HTTPException(404, "Venta no encontrada")
        if v["anulada"]:
            raise HTTPException(409, "Esa venta ya está anulada")
        lineas = con.execute(
            "SELECT producto_id, cantidad FROM venta_lineas WHERE venta_id = ?", (vid,)
        ).fetchall()
        for linea in lineas:
            con.execute(
                "UPDATE productos SET stock = stock + ?, actualizado_en = datetime('now') WHERE id = ?",
                (linea["cantidad"], linea["producto_id"]),
            )
            con.execute(
                """INSERT INTO movimientos (producto_id, cantidad, motivo, usuario_id)
                   VALUES (?, ?, 'anulacion', ?)""",
                (linea["producto_id"], linea["cantidad"], sesion["id"]),
            )
        con.execute(
            "UPDATE ventas SET anulada = 1, anulada_en = datetime('now') WHERE id = ?", (vid,)
        )
    return {"ok": True, "venta_id": vid, "total": v["total"], "lineas": len(lineas)}


# ---------------------------------------------------------------- informes

def _fecha(texto: str, por_defecto: str) -> str:
    texto = (texto or "").strip()
    if not texto:
        return por_defecto
    try:
        return datetime.strptime(texto, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise HTTPException(400, "Fecha inválida: usa el formato AAAA-MM-DD")


def _rango(desde: str = "", hasta: str = "") -> tuple[str, str]:
    """Rango de fechas del informe. Sin parámetros = hoy."""
    hoy = date.today().isoformat()
    if desde and not hasta:
        return _fecha(desde, hoy), hoy
    if hasta and not desde:
        fin = _fecha(hasta, hoy)
        return fin, fin
    if desde and hasta:
        ini, fin = _fecha(desde, hoy), _fecha(hasta, hoy)
        return (fin, ini) if ini > fin else (ini, fin)
    return hoy, hoy


@app.get("/api/resumen")
def resumen(desde: str = "", hasta: str = "", sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    ini, fin = _rango(desde, hasta)
    with db() as con:
        tot = con.execute(
            """SELECT COALESCE(SUM(total), 0) total, COUNT(*) n, COALESCE(AVG(total), 0) promedio
               FROM ventas WHERE date(creado_en, 'localtime') BETWEEN ? AND ? AND anulada = 0""",
            (ini, fin),
        ).fetchone()
        por_dia = con.execute(
            """SELECT date(creado_en, 'localtime') dia, COALESCE(SUM(total), 0) total, COUNT(*) n
               FROM ventas WHERE date(creado_en, 'localtime') BETWEEN ? AND ? AND anulada = 0
               GROUP BY dia ORDER BY dia DESC""",
            (ini, fin),
        ).fetchall()
        por_pago = con.execute(
            """SELECT pago, COALESCE(SUM(total), 0) total, COUNT(*) n
               FROM ventas WHERE date(creado_en, 'localtime') BETWEEN ? AND ? AND anulada = 0
               GROUP BY pago ORDER BY total DESC""",
            (ini, fin),
        ).fetchall()
        top = con.execute(
            """SELECT l.nombre, SUM(l.cantidad) cant, SUM(l.precio * l.cantidad) monto
               FROM venta_lineas l JOIN ventas v ON v.id = l.venta_id
               WHERE date(v.creado_en, 'localtime') BETWEEN ? AND ? AND v.anulada = 0
               GROUP BY l.nombre ORDER BY monto DESC LIMIT 5""",
            (ini, fin),
        ).fetchall()
        bajo = con.execute(
            """SELECT id, nombre, stock, stock_minimo FROM productos
               WHERE activo = 1 AND stock <= stock_minimo ORDER BY stock ASC, nombre LIMIT 30"""
        ).fetchall()
        # Utilidad del período: plata vendida menos lo que costaba esa mercadería.
        # Las boletas viejas no tienen costo guardado; se informan aparte en vez de
        # contarlas como ganancia pura.
        costo = con.execute(
            """SELECT COALESCE(SUM(CASE WHEN l.costo_unitario IS NOT NULL
                                       THEN l.costo_unitario * l.cantidad ELSE 0 END), 0) costo,
                      SUM(CASE WHEN l.costo_unitario IS NULL THEN 1 ELSE 0 END) sin_costo,
                      COUNT(*) lineas
               FROM venta_lineas l JOIN ventas v ON v.id = l.venta_id
               WHERE date(v.creado_en, 'localtime') BETWEEN ? AND ? AND v.anulada = 0""",
            (ini, fin),
        ).fetchone()
        inventario = con.execute(
            """SELECT COALESCE(SUM(precio_compra * stock), 0) valor,
                      COALESCE(SUM(precio * stock), 0) venta,
                      SUM(CASE WHEN COALESCE(precio_compra, 0) = 0 THEN 1 ELSE 0 END) sin_costo,
                      COUNT(*) total
               FROM productos WHERE activo = 1"""
        ).fetchone()
    total = tot["total"]
    margen = round(total - costo["costo"])
    return {
        "desde": ini,
        "hasta": fin,
        # llaves antiguas: la pantalla de inicio y las pruebas viejas las usan
        "ventas_hoy": tot["n"],
        "total_hoy": total,
        "top_hoy": [dict(r) for r in top],
        "stock_bajo": [dict(r) for r in bajo],
        # informe por rango
        "n_ventas": tot["n"],
        "total": total,
        "ticket_promedio": round(tot["promedio"]),
        "por_dia": [dict(r) for r in por_dia],
        "por_pago": [dict(r) for r in por_pago],
        "top": [dict(r) for r in top],
        "stock_critico_n": len(bajo),
        # utilidad y valor de la bodega
        "costo_vendido": round(costo["costo"]),
        "margen": margen,
        "margen_pct": round(margen * 100 / total, 1) if total else None,
        "lineas_sin_costo": costo["sin_costo"] or 0,
        "valor_inventario": round(inventario["valor"]),
        "valor_inventario_venta": round(inventario["venta"]),
        # Si faltan costos, la ganancia y el valor de bodega salen inflados: mejor decirlo.
        "productos_sin_costo": inventario["sin_costo"] or 0,
        "productos_total": inventario["total"] or 0,
    }


# ---------------------------------------------------------------- cierre de caja

def _totales_del_dia(con, dia: str) -> dict:
    """Plata del día separada por forma de pago, sin contar las ventas anuladas."""
    filas = con.execute(
        """SELECT pago, COALESCE(SUM(total), 0) total, COUNT(*) n
           FROM ventas
           WHERE date(creado_en, 'localtime') = ? AND anulada = 0
           GROUP BY pago""",
        (dia,),
    ).fetchall()
    montos = {f["pago"]: f["total"] for f in filas}
    return {
        "efectivo": montos.get("efectivo", 0),
        "debito": montos.get("debito", 0),
        "transferencia": montos.get("transferencia", 0),
        "total": sum(montos.values()),
        "por_pago": [dict(f) for f in filas],
    }


@app.get("/api/cierre")
def ver_cierre(fecha: str = "", sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Lo que debería haber en la caja del día y, si ya se cerró, lo que se contó."""
    requiere(sesion)
    dia = _fecha(fecha, date.today().isoformat())
    with db() as con:
        datos = _totales_del_dia(con, dia)
        guardado = con.execute("SELECT * FROM cierres WHERE fecha = ?", (dia,)).fetchone()
    return {
        "fecha": dia,
        **datos,
        # El vuelto solo se controla contra el efectivo: el débito no está en la caja.
        "cierre": dict(guardado) if guardado else None,
    }


@app.post("/api/cierre")
def cerrar_caja(body: CierreIn, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Guarda el conteo de caja del día. Si ya había un cierre de ese día, lo corrige."""
    requiere(sesion)
    dia = _fecha(body.fecha, date.today().isoformat())
    with db() as con:
        datos = _totales_del_dia(con, dia)
        diferencia = body.contado - datos["efectivo"]
        con.execute(
            """INSERT INTO cierres (fecha, efectivo, debito, transferencia, total, contado,
                                    diferencia, usuario_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(fecha) DO UPDATE SET
                   efectivo = excluded.efectivo, debito = excluded.debito,
                   transferencia = excluded.transferencia, total = excluded.total,
                   contado = excluded.contado, diferencia = excluded.diferencia,
                   usuario_id = excluded.usuario_id, creado_en = datetime('now')""",
            (dia, datos["efectivo"], datos["debito"], datos["transferencia"], datos["total"],
             body.contado, diferencia, sesion["id"]),
        )
        guardado = con.execute("SELECT * FROM cierres WHERE fecha = ?", (dia,)).fetchone()
    return {"ok": True, "fecha": dia, "diferencia": diferencia, "cierre": dict(guardado)}


@app.get("/api/ranking/ventas")
def ranking_ventas(desde: str = "", hasta: str = "", orden: str = "monto",
                   limite: int = 20, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Productos más vendidos del rango: unidades, plata y porcentaje del total."""
    requiere(sesion)
    ini, fin = _rango(desde, hasta)
    campo = {"monto": "monto", "cantidad": "cant", "nombre": "l.nombre"}.get(orden, "monto")
    with db() as con:
        filas = con.execute(
            f"""SELECT l.producto_id, l.nombre, SUM(l.cantidad) cant,
                       SUM(l.precio * l.cantidad) monto, COUNT(DISTINCT v.id) boletas
                FROM venta_lineas l JOIN ventas v ON v.id = l.venta_id
                WHERE date(v.creado_en, 'localtime') BETWEEN ? AND ? AND v.anulada = 0
                GROUP BY l.producto_id, l.nombre
                ORDER BY {campo} DESC LIMIT ?""",
            (ini, fin, max(1, min(limite, 100))),
        ).fetchall()
        total = con.execute(
            """SELECT COALESCE(SUM(total), 0) t FROM ventas
               WHERE date(creado_en, 'localtime') BETWEEN ? AND ? AND anulada = 0""",
            (ini, fin),
        ).fetchone()["t"]
    salida = []
    for i, r in enumerate(filas, 1):
        d = dict(r)
        d["puesto"] = i
        d["porcentaje"] = round(100 * d["monto"] / total, 1) if total else 0.0
        salida.append(d)
    return {"desde": ini, "hasta": fin, "total": total, "filas": salida}


@app.get("/api/inventario")
def inventario(orden: str = "valor", categoria: str = "", buscar: str = "",
               sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Ranking de inventario valorizado, listo para editar en la tabla."""
    requiere(sesion)
    campo = {"valor": "precio_compra * stock", "stock": "stock", "precio": "precio",
             "margen": "(precio - precio_compra) * stock",
             "nombre": "nombre", "categoria": "categoria"}.get(orden, "precio_compra * stock")
    q = f"%{buscar.strip().lower()}%"
    with db() as con:
        filas = con.execute(
            f"""SELECT p.id, p.nombre, p.codigo, p.precio, p.precio_compra, p.unidad,
                       p.descripcion, p.stock, p.categoria, p.stock_minimo,
                       p.proveedor_id, p.sku_proveedor, pr.nombre AS proveedor,
                       ROUND(p.precio_compra * p.stock) valor,
                       ROUND(p.precio * p.stock) valor_venta
                FROM productos p
                LEFT JOIN proveedores pr ON pr.id = p.proveedor_id
                WHERE p.activo = 1
                  AND (LOWER(p.nombre) LIKE ? OR COALESCE(p.codigo, '') LIKE ?)
                  AND (? = '' OR p.categoria = ?)
                ORDER BY {campo} DESC, p.nombre LIMIT 500""",
            (q, q, categoria, categoria),
        ).fetchall()
        categorias = [r["categoria"] for r in con.execute(
            "SELECT DISTINCT categoria FROM productos WHERE activo = 1 ORDER BY categoria"
        )]
    salida = []
    for r in filas:
        d = dict(r)
        minimo = d["stock_minimo"] if d["stock_minimo"] is not None else UMBRAL_STOCK
        d["estado"] = "sin" if d["stock"] <= 0 else ("critico" if d["stock"] <= minimo else "ok")
        # El costo de la mercadería es lo que costó comprarla; el margen es lo que
        # se ganaría si se vendiera toda. Sin costo cargado el margen es desconocido:
        # mostrarlo como "todo ganancia" sería mentirle al dueño.
        costo = d["precio_compra"] or 0
        if costo:
            d["margen"] = round((d["precio"] - costo) * (d["stock"] or 0))
            d["margen_unidad"] = round(d["precio"] - costo)
            d["margen_pct"] = round((d["precio"] - costo) / d["precio"] * 100, 1) if d["precio"] else 0
        else:
            d["margen"] = d["margen_unidad"] = d["margen_pct"] = None
        salida.append(d)
    total_costo = sum(d["valor"] or 0 for d in salida)
    total_venta = sum(d["valor_venta"] or 0 for d in salida)
    total_margen = sum(d["margen"] or 0 for d in salida)
    return {"filas": salida, "categorias": categorias, "total_valor": total_costo,
            "total_costo": total_costo, "total_venta": total_venta,
            "total_margen": total_margen,
            "sin_costo": sum(1 for d in salida if not d["precio_compra"]),
            "unidades": sum(d["stock"] or 0 for d in salida)}


# ---------------------------------------------------------------- stock

@app.post("/api/movimientos")
def movimiento(body: MovimientoIn, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Ajuste puntual de stock con un motivo del catálogo. El signo de la cantidad
    tiene que corresponder al motivo: una merma no puede sumar stock."""
    requiere(sesion)
    if body.cantidad == 0:
        raise HTTPException(400, "Cantidad no puede ser 0")
    if body.motivo not in MOTIVOS:
        raise HTTPException(400, "Ese motivo no existe")
    nombre_motivo, signo = MOTIVOS[body.motivo]
    if signo > 0 and body.cantidad < 0:
        raise HTTPException(400, f"{nombre_motivo} suma stock, no lo resta")
    if signo < 0 and body.cantidad > 0:
        raise HTTPException(400, f"{nombre_motivo} resta stock, no lo suma")
    with db() as con:
        p = con.execute("SELECT * FROM productos WHERE id = ? AND activo = 1", (body.producto_id,)).fetchone()
        if not p:
            raise HTTPException(404, "Producto no encontrado")
        nuevo = p["stock"] + body.cantidad
        if nuevo < 0:
            raise HTTPException(409, f"Stock quedaría negativo ({p['nombre']})")
        con.execute("UPDATE productos SET stock = ?, actualizado_en = datetime('now') WHERE id = ?",
                    (nuevo, body.producto_id))
        con.execute(
            """INSERT INTO movimientos (producto_id, cantidad, motivo, usuario_id, costo_unitario)
               VALUES (?, ?, ?, ?, ?)""",
            (body.producto_id, body.cantidad, body.motivo, sesion["id"],
             float(p["precio_compra"] or 0)),
        )
    return {"ok": True, "stock": nuevo}


@app.get("/api/movimientos")
def listar_movimientos(producto_id: Optional[int] = None, limit: int = 50,
                       motivo: str = "", desde: str = "", hasta: str = "",
                       sesion: Optional[dict] = Depends(sesion_actual)) -> list[dict]:
    """Kardex: qué entró y qué salió, con motivo, costo, documento y quién lo hizo."""
    requiere(sesion)
    filtros, valores = [], []
    if producto_id:
        filtros.append("m.producto_id = ?")
        valores.append(producto_id)
    if motivo:
        filtros.append("m.motivo = ?")
        valores.append(motivo)
    if desde or hasta:
        ini, fin = _rango(desde, hasta)
        filtros.append("date(m.creado_en, 'localtime') BETWEEN ? AND ?")
        valores += [ini, fin]
    donde = ("WHERE " + " AND ".join(filtros)) if filtros else ""
    valores.append(min(max(limit, 1), 500))
    with db() as con:
        rows = con.execute(
            f"""SELECT m.*, p.nombre, u.usuario,
                       COALESCE(m.cantidad * m.costo_unitario, 0) valor
                FROM movimientos m
                JOIN productos p ON p.id = m.producto_id
                LEFT JOIN usuarios u ON u.id = m.usuario_id
                {donde}
                ORDER BY m.id DESC LIMIT ?""", valores).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- importar planilla
#
# El dueño mantiene su inventario en Excel. Ademas de pegar CSV, ahora se sube el
# .xlsx tal cual: se lee la primera hoja, se reconocen las columnas por su nombre
# (con o sin tilde) y se muestra un resumen antes de escribir nada.

CABECERAS = {
    "nombre": {"nombre", "producto", "articulo", "descripcion", "detalle"},
    "precio": {"precio", "valor", "precio venta", "precio unitario", "pvp", "precio de venta"},
    "costo": {"costo", "precio compra", "precio de compra", "precio costo", "costo unitario"},
    "stock": {"stock", "cantidad", "existencia", "existencias", "unidades"},
    "codigo": {"codigo", "codigo barra", "codigo de barra", "barra", "ean", "sku"},
    "categoria": {"categoria", "rubro", "familia", "tipo", "seccion"},
    "stock_minimo": {"minimo", "stock minimo", "minimo stock", "aviso", "alerta", "min"},
    "unidad": {"unidad", "unidad de venta", "medida", "presentacion"},
}


def _plano(texto: Any) -> str:
    """Minúsculas sin tildes ni signos, para comparar cabeceras de planillas."""
    limpio = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return " ".join(limpio.lower().replace("_", " ").replace("-", " ").split())


def _a_pesos(valor: Any) -> int:
    if isinstance(valor, bool):
        return 0
    if isinstance(valor, (int, float)):
        return int(round(float(valor)))
    texto = str(valor or "").strip().replace("$", "").replace(" ", "")
    if not texto:
        return 0
    if "." in texto and "," in texto:      # 1.234,50 -> 1234.50
        texto = texto.replace(".", "").replace(",", ".")
    elif "," in texto:                     # 1234,50 -> 1234.50
        texto = texto.replace(",", ".")
    elif texto.count(".") == 1 and texto.split(".")[-1].isdigit() and len(texto.split(".")[-1]) == 3:
        texto = texto.replace(".", "")     # 1.234 se lee como mil doscientos
    return int(round(float(texto)))


def _a_numero(valor: Any) -> float:
    if isinstance(valor, bool):
        return 0.0
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor or "").strip().replace(",", ".")
    return float(texto) if texto else 0.0


def _mapa_columnas(fila: list) -> dict[str, int] | None:
    """Devuelve {campo: indice} si la fila es una cabecera conocida."""
    mapa: dict[str, int] = {}
    for i, celda in enumerate(fila):
        texto = _plano(celda)
        for campo, alias in CABECERAS.items():
            if texto in alias and campo not in mapa:
                mapa[campo] = i
    return mapa if "nombre" in mapa else None


def _leer_csv(texto: str) -> list[list]:
    muestra = texto[:2000]
    try:
        dialecto = csv.Sniffer().sniff(muestra, delimiters=",;\t|")
        lector = csv.reader(io.StringIO(texto), dialecto)
    except csv.Error:
        lector = csv.reader(io.StringIO(texto))
    return [f for f in lector]


def _leer_xlsx(datos: bytes) -> list[list]:
    from openpyxl import load_workbook  # import perezoso: solo si suben Excel
    libro = load_workbook(io.BytesIO(datos), read_only=True, data_only=True)
    hoja = libro.worksheets[0]
    filas = [list(f) for f in hoja.iter_rows(values_only=True)]
    libro.close()
    return filas


def _normalizar_filas(filas: list[list]) -> tuple[list[dict], list[str]]:
    """De filas crudas a productos listos para guardar, con los errores aparte."""
    filas = [f for f in filas if f and any(str(c).strip() for c in f if c is not None)]
    if not filas:
        raise HTTPException(400, "El archivo no tiene datos")
    mapa = _mapa_columnas(filas[0])
    hay_cabecera = mapa is not None
    datos = filas[1:] if hay_cabecera else filas
    if mapa is None:
        mapa = {"nombre": 0, "precio": 1, "stock": 2, "codigo": 3}
    validas, errores = [], []
    for i, fila in enumerate(datos, 2 if hay_cabecera else 1):
        def celda(campo: str) -> Any:
            pos = mapa.get(campo)
            return fila[pos] if pos is not None and pos < len(fila) else None

        nombre = str(celda("nombre") or "").strip()[:120]
        if not nombre:
            continue
        try:
            precio = _a_pesos(celda("precio"))
            stock = _a_numero(celda("stock"))
            codigo = str(celda("codigo") or "").strip()[:64] or None
            categoria = str(celda("categoria") or "").strip()[:60] or "General"
            minimo = _a_numero(celda("stock_minimo")) if celda("stock_minimo") not in (None, "") else UMBRAL_STOCK
            costo = _a_pesos(celda("costo")) if celda("costo") not in (None, "") else 0
            unidad = str(celda("unidad") or "").strip()[:20] or "und"
        except (TypeError, ValueError):
            errores.append(f"Fila {i}: precio o stock inválido")
            continue
        if precio < 0 or stock < 0:
            errores.append(f"Fila {i}: precio o stock negativo")
            continue
        validas.append({"nombre": nombre, "precio": precio, "stock": stock,
                        "codigo": codigo, "categoria": categoria, "minimo": minimo,
                        "costo": max(0, costo), "unidad": unidad})
    return validas, errores


def _aplicar_filas(con: sqlite3.Connection, filas: list[dict], usuario_id: int) -> tuple[int, int]:
    creados = actualizados = 0
    for f in filas:
        existente = con.execute(
            """SELECT id, stock, precio_compra FROM productos
               WHERE (codigo IS NOT NULL AND codigo = ?) OR LOWER(nombre) = LOWER(?)""",
            (f["codigo"] or "\x00", f["nombre"]),
        ).fetchone()
        if existente:
            # Si la planilla no trae costo, se conserva el que ya tenía el producto:
            # nunca se borra un costo por subir una lista sin esa columna.
            costo = f["costo"] if f["costo"] else (existente["precio_compra"] or 0)
            con.execute(
                """UPDATE productos SET precio = ?, stock = ?, activo = 1, categoria = ?,
                   stock_minimo = ?, precio_compra = ?, unidad = ?,
                   actualizado_en = datetime('now') WHERE id = ?""",
                (f["precio"], f["stock"], f["categoria"], f["minimo"], costo, f["unidad"],
                 existente["id"]),
            )
            con.execute(
                """INSERT INTO movimientos (producto_id, cantidad, motivo, usuario_id, costo_unitario)
                   VALUES (?, ?, 'importacion', ?, ?)""",
                (existente["id"], f["stock"] - existente["stock"], usuario_id, costo),
            )
            actualizados += 1
        else:
            cur = con.execute(
                """INSERT INTO productos (nombre, precio, stock, codigo, categoria, stock_minimo,
                                          precio_compra, unidad)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (f["nombre"], f["precio"], f["stock"], f["codigo"], f["categoria"], f["minimo"],
                 f["costo"], f["unidad"]),
            )
            con.execute(
                """INSERT INTO movimientos (producto_id, cantidad, motivo, usuario_id, costo_unitario)
                   VALUES (?, ?, 'importacion', ?, ?)""",
                (cur.lastrowid, f["stock"], usuario_id, f["costo"]),
            )
            creados += 1
    return creados, actualizados


@app.post("/api/importar")
async def importar(request: Request, aplicar: bool = False,
                   sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Importa CSV pegado como texto. Vista previa salvo aplicar=true."""
    requiere(sesion)
    raw = (await request.body()).decode("utf-8-sig", errors="replace").strip()
    if not raw:
        raise HTTPException(400, "Archivo vacío")
    filas, errores = _normalizar_filas(_leer_csv(raw))
    if not aplicar:
        return {"preview": True, "filas_validas": len(filas), "errores": errores[:10]}
    respaldo_del_dia()
    with db() as con:
        creados, actualizados = _aplicar_filas(con, filas, sesion["id"])
    return {"ok": True, "creados": creados, "actualizados": actualizados, "errores": errores[:10]}


@app.post("/api/importar/archivo")
async def importar_archivo(archivo: UploadFile = File(...), aplicar: bool = False,
                           sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Sube la planilla del dueño: .xlsx de Excel, o .csv/.txt con separador punto y coma."""
    requiere(sesion)
    datos = await archivo.read()
    if not datos:
        raise HTTPException(400, "El archivo está vacío")
    nombre = (archivo.filename or "").lower()
    if nombre.endswith((".xlsx", ".xlsm")):
        filas_crudas = _leer_xlsx(datos)
    elif nombre.endswith(".xls"):
        raise HTTPException(400, "El formato .xls viejo no se puede leer: guárdalo como .xlsx")
    elif nombre.endswith((".csv", ".txt")):
        filas_crudas = _leer_csv(datos.decode("utf-8-sig", errors="replace"))
    else:
        raise HTTPException(400, "Sube un archivo .xlsx o .csv")
    filas, errores = _normalizar_filas(filas_crudas)
    if not filas and not errores:
        raise HTTPException(400, "No se encontró la columna «nombre» en la planilla")
    if not aplicar:
        return {"preview": True, "filas_validas": len(filas), "errores": errores[:10],
                "archivo": archivo.filename}
    respaldo_del_dia()
    crear_respaldo("antes-importar")
    with db() as con:
        creados, actualizados = _aplicar_filas(con, filas, sesion["id"])
    return {"ok": True, "creados": creados, "actualizados": actualizados,
            "errores": errores[:10], "archivo": archivo.filename}


@app.get("/api/exportar/inventario.xlsx")
def exportar_inventario(sesion: Optional[dict] = Depends(sesion_actual)):
    """Baja el inventario como planilla editable, con las mismas columnas que importa."""
    requiere(sesion)
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    with db() as con:
        filas = con.execute(
            """SELECT nombre, precio, precio_compra, stock, COALESCE(codigo, ''), categoria,
                      stock_minimo, unidad
               FROM productos WHERE activo = 1 ORDER BY categoria, nombre"""
        ).fetchall()
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Inventario"
    titulos = ["nombre", "precio", "costo", "stock", "codigo", "categoria", "stock_minimo", "unidad"]
    hoja.append(titulos)
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="136B39")
    for f in filas:
        hoja.append(list(f))
    for columna, ancho in zip("ABCDEFGH", (38, 12, 12, 10, 18, 18, 14, 10)):
        hoja.column_dimensions[columna].width = ancho
    hoja.freeze_panes = "A2"
    salida = io.BytesIO()
    libro.save(salida)
    return Response(
        content=salida.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="inventario-mercadito.xlsx"'},
    )


# ---------------------------------------------------------------- respaldos API

@app.get("/api/respaldos")
def api_respaldos(sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    return {"respaldos": listar_respaldos()}


@app.post("/api/respaldos")
def api_crear_respaldo(sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    nuevo = crear_respaldo("manual")
    return {"ok": True, "respaldo": nuevo, "respaldos": listar_respaldos()}


@app.get("/api/respaldos/descargar")
def api_descargar_respaldo(archivo: str, sesion: Optional[dict] = Depends(sesion_actual)):
    requiere(sesion)
    ruta = _ruta_respaldo(archivo)
    return FileResponse(ruta, filename=os.path.basename(ruta),
                        media_type="application/octet-stream")


@app.post("/api/respaldos/restaurar")
def api_restaurar_respaldo(body: RestaurarIn, sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    """Vuelve a una copia anterior. Primero guarda la base actual, para poder deshacer."""
    requiere(sesion)
    if MODO_DEMO:
        raise HTTPException(403, "El modo demo no restaura respaldos")
    origen = _ruta_respaldo(body.archivo)
    previo = crear_respaldo("antes-restaurar")
    con = sqlite3.connect(origen, timeout=10)
    try:
        destino = sqlite3.connect(DB_PATH, timeout=10)
        try:
            con.backup(destino)
        finally:
            destino.close()
    finally:
        con.close()
    # La copia restaurada puede ser de una version anterior del esquema
    migrar()
    return {"ok": True, "restaurado": os.path.basename(origen), "respaldo_previo": previo["archivo"]}



# ---------------------------------------------------------------- demo data

DEMO = [
    ("Pan de molde", 1200, 20, "Panadería"), ("Leche entera 1L", 1150, 30, "Lácteos"),
    ("Huevos docena", 3500, 15, "Huevos"), ("Arroz 1kg", 1400, 25, "Básicos"),
    ("Fideos 400g", 950, 40, "Básicos"), ("Azúcar 1kg", 1300, 22, "Básicos"),
    ("Aceite 1L", 2800, 12, "Básicos"), ("Harina 1kg", 1100, 18, "Básicos"),
    ("Café 250g", 4200, 8, "Desayuno"), ("Té caja 25", 1800, 14, "Desayuno"),
    ("Coca-Cola 1.5L", 1900, 24, "Bebidas"), ("Sprite 1.5L", 1900, 10, "Bebidas"),
    ("Agua sin gas 1.5L", 1000, 36, "Bebidas"), ("Papas fritas 150g", 1300, 20, "Snacks"),
    ("Detergente 900ml", 2400, 9, "Aseo"), ("Jabón manos", 1500, 11, "Aseo"),
    ("Papel higiénico 4u", 3200, 16, "Aseo"), ("Sal 1kg", 700, 28, "Básicos"),
    ("Atún 160g", 1600, 19, "Conservas"), ("Salsa tomate 400g", 1100, 21, "Conservas"),
    ("Completos pack", 2600, 7, "Cecinas"), ("Viena package", 2200, 8, "Cecinas"),
    ("Queso láminas 200g", 3900, 6, "Lácteos"), ("Jamón 200g", 3600, 6, "Cecinas"),
    ("Mantequilla 250g", 2900, 10, "Lácteos"), ("Yogurt fresa 125g", 450, 48, "Lácteos"),
    ("Cereal kids", 2800, 9, "Desayuno"), ("Galletas vino", 900, 25, "Snacks"),
    ("Maní salado 200g", 1200, 17, "Snacks"), ("Bolsas basura 10u", 1700, 13, "Aseo"),
]


@app.post("/api/demo/cargar")
def cargar_demo(sesion: Optional[dict] = Depends(sesion_actual)) -> dict:
    requiere(sesion)
    with db() as con:
        # demo fills an empty or product-free system only
        hay = con.execute("SELECT COUNT(*) n FROM productos").fetchone()["n"]
        if hay:
            raise HTTPException(409, "Ya hay productos cargados")
        for nombre, precio, stock, categoria in DEMO:
            con.execute(
                """INSERT INTO productos (nombre, precio, stock, categoria, stock_minimo)
                   VALUES (?, ?, ?, ?, ?)""",
                (nombre, precio, stock, categoria, max(3, round(stock * 0.25))),
            )
    return {"ok": True, "productos": len(DEMO)}


@app.get("/api/salud")
def salud() -> dict:
    return {"ok": True}


# ---------------------------------------------------------------- static

# Respaldo automático al arrancar (máximo uno cada 24 h). Si falla, la app igual parte.
try:
    respaldo_del_dia()
except (OSError, sqlite3.Error):
    pass

app.mount("/", StaticFiles(directory="static", html=True), name="static")


@app.exception_handler(HTTPException)
async def http_exc(request: Request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
