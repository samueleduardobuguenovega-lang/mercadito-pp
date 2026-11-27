"""Functional tests for the Mercadito P&P API (isolated DB per run)."""
import os
import tempfile

os.environ["DB_PATH"] = tempfile.mkdtemp() + "/test.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from server.app import app  # noqa: E402

c = TestClient(app)


@pytest.fixture(scope="module", autouse=True)
def _instalado():
    """Ensure one owner exists and the shared client is logged in."""
    if c.get("/api/estado").json()["primera_vez"]:
        r = c.post("/api/instalar", json={"usuario": "dueno", "pin": "1234"})
        assert r.status_code == 200, r.text


def test_salud_y_estado_inicial():
    assert c.get("/api/salud").status_code == 200


def test_api_rechaza_sin_sesion():
    anonimo = TestClient(app)
    r = anonimo.post("/api/productos", json={"nombre": "X", "precio": 1})
    assert r.status_code == 401
    assert anonimo.get("/api/productos").status_code == 401


def test_pin_incorrecto_rechazado():
    r = TestClient(app).post("/api/login", json={"usuario": "dueno", "pin": "9999"})
    assert r.status_code == 401


def test_producto_crud():
    r = c.post("/api/productos", json={"nombre": "Pan", "precio": 1200, "stock": 10, "codigo": "7801"})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert c.get("/api/productos", params={"buscar": "pan"}).json()[0]["nombre"] == "Pan"
    r = c.put(f"/api/productos/{pid}", json={"nombre": "Pan blanco", "precio": 1300, "stock": 8, "codigo": "7801"})
    assert r.json()["precio"] == 1300 and r.json()["stock"] == 8
    # Duplicate barcode rejected
    assert c.post("/api/productos", json={"nombre": "Otro", "precio": 1, "codigo": "7801"}).status_code == 409
    # Soft delete hides it from the active list
    assert c.delete(f"/api/productos/{pid}").json()["ok"]
    assert c.get("/api/productos", params={"buscar": "pan blanco"}).json() == []


def test_venta_descuenta_stock_y_rechaza_exceso():
    pid = c.post("/api/productos", json={"nombre": "Bebida", "precio": 1000, "stock": 3}).json()["id"]
    r = c.post("/api/ventas", json={"items": [{"producto_id": pid, "cantidad": 2}], "pago": "efectivo"})
    assert r.json()["total"] == 2000
    assert c.get("/api/productos").json()[0]["stock"] == 1
    assert c.post("/api/ventas", json={"items": [{"producto_id": pid, "cantidad": 5}]}).status_code == 409
    # Stock unchanged after rejected sale
    assert c.get("/api/productos").json()[0]["stock"] == 1


def test_resumen_y_movimientos():
    pid = c.post("/api/productos", json={"nombre": "Caramilo", "precio": 100, "stock": 50}).json()["id"]
    c.post("/api/ventas", json={"items": [{"producto_id": pid, "cantidad": 3}]})
    r = c.post("/api/movimientos", json={"producto_id": pid, "cantidad": 20, "motivo": "compra"})
    assert r.json()["stock"] == 67
    r = c.get("/api/resumen")
    assert r.json()["ventas_hoy"] >= 1 and r.json()["total_hoy"] >= 300
    assert any(m["motivo"] == "compra" for m in c.get("/api/movimientos", params={"producto_id": pid}).json())


def test_importar_csv_preview_y_aplicar():
    csv = "nombre,precio,stock,codigo\nManzanas,800,25,7801001\nPan nuevo,1200,10,\n"
    r = c.post("/api/importar", content=csv.encode())
    assert r.json()["preview"] is True and r.json()["filas_validas"] == 2
    # Preview must not write
    assert c.get("/api/productos", params={"buscar": "manzanas"}).json() == []
    r = c.post("/api/importar?aplicar=true", content=csv.encode())
    assert r.json()["creados"] == 2
    # Re-import updates by name instead of duplicating
    csv2 = "nombre,precio,stock\nManzanas,900,30\n"
    r = c.post("/api/importar?aplicar=true", content=csv2.encode())
    assert r.json()["actualizados"] == 1 and r.json()["creados"] == 0
    p = c.get("/api/productos", params={"buscar": "manzanas"}).json()[0]
    assert p["precio"] == 900 and p["stock"] == 30


def test_demo_carga_30_y_rechaza_doble(monkeypatch):
    import server.app as sa
    monkeypatch.setattr(sa, "DB_PATH", tempfile.mkdtemp() + "/demo.db")
    sa.inicializar()
    d = TestClient(app)
    d.post("/api/instalar", json={"usuario": "dueno2", "pin": "1234"})
    r = d.post("/api/demo/cargar")
    assert r.status_code == 200 and r.json()["productos"] >= 30
    assert d.post("/api/demo/cargar").status_code == 409


def test_modo_demo_entra_sin_login(monkeypatch):
    """En modo demo cualquiera entra como invitado, sin PIN, y no puede instalar."""
    import server.app as sa
    monkeypatch.setattr(sa, "DB_PATH", tempfile.mkdtemp() + "/demo_abierta.db")
    monkeypatch.setattr(sa, "MODO_DEMO", True)
    sa.inicializar()
    anonimo = TestClient(app)
    assert anonimo.get("/api/estado").json()["modo_demo"] is True
    yo = anonimo.get("/api/yo")
    assert yo.status_code == 200 and yo.json()["usuario"] == "invitado"
    assert anonimo.get("/api/productos").status_code == 200
    r = anonimo.post("/api/productos", json={"nombre": "Pan demo", "precio": 1000, "stock": 3})
    assert r.status_code == 200, r.text
    assert anonimo.post("/api/instalar", json={"usuario": "otro", "pin": "1234"}).status_code == 403


def test_sin_demo_sigue_pidiendo_login(monkeypatch):
    """El modo demo no se filtra: sin la bandera, la API vuelve a exigir sesión."""
    import server.app as sa
    monkeypatch.setattr(sa, "DB_PATH", tempfile.mkdtemp() + "/cerrada.db")
    monkeypatch.setattr(sa, "MODO_DEMO", False)
    sa.inicializar()
    anonimo = TestClient(app)
    assert anonimo.get("/api/estado").json()["modo_demo"] is False
    assert anonimo.get("/api/yo").status_code == 401
    assert anonimo.get("/api/productos").status_code == 401


def test_anular_venta_devuelve_stock_y_sale_de_los_totales():
    pid = c.post("/api/productos", json={"nombre": "Anulable", "precio": 500, "stock": 10}).json()["id"]
    antes = c.get("/api/resumen").json()["total_hoy"]
    venta = c.post("/api/ventas", json={"items": [{"producto_id": pid, "cantidad": 4}], "pago": "efectivo"}).json()
    assert c.get("/api/resumen").json()["total_hoy"] == antes + venta["total"]

    r = c.post(f"/api/ventas/{venta['venta_id']}/anular")
    assert r.status_code == 200, r.text
    assert r.json()["total"] == venta["total"]

    producto = c.get("/api/productos", params={"buscar": "Anulable"}).json()[0]
    assert producto["stock"] == 10, "la anulación tiene que devolver el stock"
    assert c.get("/api/resumen").json()["total_hoy"] == antes, "la venta anulada no puede sumar"
    motivos = [m["motivo"] for m in c.get("/api/movimientos", params={"producto_id": pid}).json()]
    assert "anulacion" in motivos


def test_anular_dos_veces_y_venta_inexistente():
    pid = c.post("/api/productos", json={"nombre": "Doble anulacion", "precio": 100, "stock": 5}).json()["id"]
    vid = c.post("/api/ventas", json={"items": [{"producto_id": pid, "cantidad": 1}]}).json()["venta_id"]
    assert c.post(f"/api/ventas/{vid}/anular").status_code == 200
    assert c.post(f"/api/ventas/{vid}/anular").status_code == 409
    assert c.post("/api/ventas/999999/anular").status_code == 404
    # El stock se devolvió una sola vez.
    assert c.get("/api/productos", params={"buscar": "Doble anulacion"}).json()[0]["stock"] == 5


def test_historial_de_ventas_marca_las_anuladas():
    pid = c.post("/api/productos", json={"nombre": "Historial", "precio": 700, "stock": 9}).json()["id"]
    vid = c.post("/api/ventas", json={"items": [{"producto_id": pid, "cantidad": 2}]}).json()["venta_id"]
    c.post(f"/api/ventas/{vid}/anular")
    filas = c.get("/api/ventas", params={"dias": 1}).json()
    fila = next(f for f in filas if f["id"] == vid)
    assert fila["anulada"] == 1 and fila["anulada_en"]


def test_cierre_de_caja_calcula_la_diferencia_y_no_duplica():
    pid = c.post("/api/productos", json={"nombre": "Caja", "precio": 1000, "stock": 20}).json()["id"]
    c.post("/api/ventas", json={"items": [{"producto_id": pid, "cantidad": 2}], "pago": "efectivo"})
    c.post("/api/ventas", json={"items": [{"producto_id": pid, "cantidad": 1}], "pago": "debito"})

    previo = c.get("/api/cierre").json()
    assert previo["total"] == previo["efectivo"] + previo["debito"] + previo["transferencia"]
    assert previo["efectivo"] >= 2000 and previo["debito"] >= 1000

    contado = previo["efectivo"] + 500  # sobraron $500 en la caja
    r = c.post("/api/cierre", json={"contado": contado}).json()
    assert r["diferencia"] == 500
    # Cerrar de nuevo el mismo día corrige el cierre, no agrega otro.
    r2 = c.post("/api/cierre", json={"contado": contado - 200}).json()
    assert r2["diferencia"] == 300
    assert c.get("/api/cierre").json()["cierre"]["contado"] == contado - 200
