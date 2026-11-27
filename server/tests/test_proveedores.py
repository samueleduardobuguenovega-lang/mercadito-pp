"""Slice 2: proveedores como entidad propia, con plazos y productos asociados.

Lo que se defiende acá: el proveedor no es un texto suelto en el producto. Tiene
ficha, plazos (para pagarle y para que entregue) y se puede saber qué le compras
y cuánta plata tienes inmovilizada en su mercadería.
"""
import os
import tempfile

os.environ.setdefault("DB_PATH", tempfile.mkdtemp() + "/test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import server.app as sa  # noqa: E402

c = TestClient(sa.app)


@pytest.fixture(scope="module", autouse=True)
def _dueno():
    if c.get("/api/estado").json()["primera_vez"]:
        assert c.post("/api/instalar", json={"usuario": "dueno", "pin": "1234"}).status_code == 200
    else:
        assert c.post("/api/login", json={"usuario": "dueno", "pin": "1234"}).status_code == 200


def _proveedor(**cuerpo):
    cuerpo.setdefault("nombre", "Distribuidora del Norte")
    r = c.post("/api/proveedores", json=cuerpo)
    assert r.status_code == 200, r.text
    return r.json()


def _producto(**cuerpo):
    r = c.post("/api/productos", json=cuerpo)
    assert r.status_code == 200, r.text
    return r.json()


def test_crear_proveedor_guarda_la_ficha_completa():
    p = _proveedor(nombre="Lácteos Ovalle", rut="76.123.456-7", contacto="María Soto",
                   telefono="+56911112222", plazo_pago=30, plazo_entrega=3,
                   direccion="Camino Viejo 120", notas="Entrega los martes")
    assert p["nombre"] == "Lácteos Ovalle"
    assert p["plazo_pago"] == 30 and p["plazo_entrega"] == 3
    assert p["activo"] == 1
    assert p["productos"] == 0 and p["valor_costo"] == 0


def test_no_se_repiten_nombres_de_proveedor():
    _proveedor(nombre="Bebidas Sur")
    r = c.post("/api/proveedores", json={"nombre": "  bebidas sur  "})
    assert r.status_code == 409


def test_editar_proveedor():
    p = _proveedor(nombre="Abarrotes Central")
    r = c.put(f"/api/proveedores/{p['id']}",
              json={"nombre": "Abarrotes Central Ltda.", "plazo_entrega": 7,
                    "plazo_pago": 15, "telefono": "2222333"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["nombre"] == "Abarrotes Central Ltda."
    assert d["plazo_entrega"] == 7 and d["plazo_pago"] == 15


def test_producto_se_asocia_al_proveedor_y_el_inventario_lo_muestra():
    p = _proveedor(nombre="Cecinas Pérez", plazo_entrega=2)
    prod = _producto(nombre="Jamonada 200g", precio=2000, precio_compra=1400, stock=10,
                     proveedor_id=p["id"], sku_proveedor="CEC-200")
    assert prod["proveedor_id"] == p["id"]
    assert prod["sku_proveedor"] == "CEC-200"
    inv = c.get("/api/inventario", params={"buscar": "Jamonada"}).json()
    fila = inv["filas"][0]
    assert fila["proveedor"] == "Cecinas Pérez"
    assert fila["sku_proveedor"] == "CEC-200"
    # El proveedor sabe cuánta plata hay en su mercadería
    lista = c.get("/api/proveedores").json()["proveedores"]
    ceci = next(x for x in lista if x["nombre"] == "Cecinas Pérez")
    assert ceci["productos"] == 1 and ceci["valor_costo"] == 14000


def test_proveedor_inexistente_se_rechaza():
    r = c.post("/api/productos", json={"nombre": "Producto huérfano", "precio": 100,
                                       "stock": 1, "proveedor_id": 99999})
    assert r.status_code == 400


def test_quitar_el_proveedor_de_un_producto():
    p = _proveedor(nombre="Proveedor temporal")
    prod = _producto(nombre="Se desasocia", precio=500, stock=1, proveedor_id=p["id"])
    r = c.patch(f"/api/productos/{prod['id']}", json={"proveedor_id": 0})
    assert r.status_code == 200, r.text
    assert r.json()["proveedor_id"] is None


def test_proveedor_sin_productos_se_borra_de_verdad():
    p = _proveedor(nombre="Proveedor de paso")
    r = c.delete(f"/api/proveedores/{p['id']}")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "desactivado": False, "productos": 0}
    assert c.get("/api/proveedores").json()["proveedores"].count(p) == 0


def test_proveedor_con_productos_se_da_de_baja_y_no_se_borra():
    p = _proveedor(nombre="Proveedor con historia")
    _producto(nombre="Producto con historia", precio=900, stock=2, proveedor_id=p["id"])
    r = c.delete(f"/api/proveedores/{p['id']}")
    assert r.status_code == 200
    assert r.json()["desactivado"] is True and r.json()["productos"] == 1
    # Ya no se ofrece para comprar, pero el producto conserva su proveedor
    activos = [x["id"] for x in c.get("/api/proveedores").json()["proveedores"]]
    todos = [x["id"] for x in c.get("/api/proveedores", params={"incluir_bajas": True}).json()["proveedores"]]
    assert p["id"] not in activos and p["id"] in todos
    inv = c.get("/api/inventario", params={"buscar": "Producto con historia"}).json()
    assert inv["filas"][0]["proveedor"] == "Proveedor con historia"


def test_listar_los_productos_de_un_proveedor():
    p = _proveedor(nombre="Proveedor con catálogo")
    _producto(nombre="Catálogo A", precio=1000, precio_compra=700, stock=3, proveedor_id=p["id"])
    _producto(nombre="Catálogo B", precio=2000, precio_compra=1500, stock=2, proveedor_id=p["id"])
    r = c.get(f"/api/proveedores/{p['id']}/productos")
    assert r.status_code == 200
    d = r.json()
    assert d["proveedor"]["nombre"] == "Proveedor con catálogo"
    assert [x["nombre"] for x in d["productos"]] == ["Catálogo A", "Catálogo B"]
    assert sum(x["valor"] for x in d["productos"]) == 5100


def test_buscar_proveedor_por_nombre_rut_o_contacto():
    _proveedor(nombre="Búsqueda Rápida", rut="11111111-1", contacto="Pedro")
    por_nombre = c.get("/api/proveedores", params={"buscar": "rápida"}).json()["proveedores"]
    por_rut = c.get("/api/proveedores", params={"buscar": "11111111"}).json()["proveedores"]
    por_contacto = c.get("/api/proveedores", params={"buscar": "pedro"}).json()["proveedores"]
    for lista in (por_nombre, por_rut, por_contacto):
        assert any(x["nombre"] == "Búsqueda Rápida" for x in lista)


def test_migracion_crea_la_tabla_en_una_base_vieja():
    sa.migrar()
    with sa.db() as con:
        columnas = {f["name"] for f in con.execute("PRAGMA table_info(proveedores)")}
        prod = {f["name"] for f in con.execute("PRAGMA table_info(productos)")}
    assert {"nombre", "rut", "plazo_pago", "plazo_entrega", "activo"} <= columnas
    assert {"proveedor_id", "sku_proveedor"} <= prod
