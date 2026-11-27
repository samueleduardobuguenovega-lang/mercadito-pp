"""Pruebas del feedback del cliente (v3): rankings, Excel, respaldos y stock crítico."""
import io
import os
import sqlite3
import tempfile

# Igual que test_api: una base temporal por corrida, tomada antes de importar la app.
os.environ.setdefault("DB_PATH", tempfile.mkdtemp() + "/test.db")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

import server.app as sa  # noqa: E402

c = TestClient(sa.app)


@pytest.fixture(scope="module", autouse=True)
def _dueno():
    if c.get("/api/estado").json()["primera_vez"]:
        r = c.post("/api/instalar", json={"usuario": "dueno", "pin": "1234"})
        assert r.status_code == 200, r.text
    else:
        r = c.post("/api/login", json={"usuario": "dueno", "pin": "1234"})
        assert r.status_code == 200, r.text


def _producto(nombre, precio, stock, **extra):
    r = c.post("/api/productos", json={"nombre": nombre, "precio": precio, "stock": stock, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _venta_hace(dias: int, producto_id: int, cantidad: int) -> None:
    """Inserta una venta con fecha pasada, para probar los rangos del informe."""
    with sqlite3.connect(sa.DB_PATH) as con:
        con.row_factory = sqlite3.Row
        cur = con.execute(
            "INSERT INTO ventas (total, pago, creado_en) VALUES (?, 'efectivo', datetime('now', ?))",
            (1000 * cantidad, f"-{dias} days"),
        )
        vid = cur.lastrowid
        con.execute(
            "INSERT INTO venta_lineas (venta_id, producto_id, nombre, precio, cantidad) VALUES (?, ?, ?, 1000, ?)",
            (vid, producto_id, "Producto histórico", cantidad),
        )


def test_migracion_agrega_columnas_sin_perder_datos():
    with sqlite3.connect(sa.DB_PATH) as con:
        columnas = {f[1] for f in con.execute("PRAGMA table_info(productos)")}
    assert {"categoria", "stock_minimo"} <= columnas
    # Correrla de nuevo no rompe nada
    sa.migrar()
    sa.migrar()


def test_ranking_ventas_ordena_y_calcula_porcentaje():
    a = _producto("Ranking A", 2000, 50)
    b = _producto("Ranking B", 1000, 50)
    c.post("/api/ventas", json={"items": [{"producto_id": a["id"], "cantidad": 3},
                                          {"producto_id": b["id"], "cantidad": 1}]})
    r = c.get("/api/ranking/ventas", params={"limite": 100}).json()
    fila_a = next(f for f in r["filas"] if f["nombre"] == "Ranking A")
    fila_b = next(f for f in r["filas"] if f["nombre"] == "Ranking B")
    assert (fila_a["cant"], fila_a["monto"], fila_a["puesto"]) == (3, 6000, 1)
    assert fila_b["monto"] == 1000
    assert 0 < fila_b["porcentaje"] < fila_a["porcentaje"] <= 100
    # Orden por unidades: la lista queda de mayor a menor
    r = c.get("/api/ranking/ventas", params={"orden": "cantidad", "limite": 100}).json()
    cantidades = [f["cant"] for f in r["filas"]]
    assert cantidades == sorted(cantidades, reverse=True)
    assert r["filas"][0]["cant"] >= 3


def test_informe_por_fechas_distingue_dias():
    p = _producto("Histórico", 1000, 100)
    _venta_hace(10, p["id"], 5)
    hoy = c.get("/api/resumen").json()
    rango = c.get("/api/resumen", params={"desde": "2000-01-01", "hasta": "2999-12-31"}).json()
    assert rango["n_ventas"] >= hoy["n_ventas"]
    dias = {d["dia"]: d["total"] for d in rango["por_dia"]}
    assert 5000 in dias.values()
    assert rango["ticket_promedio"] >= 1
    assert rango["por_pago"][0]["pago"] == "efectivo"
    # Rango invertido se endereza solo
    invertido = c.get("/api/resumen", params={"desde": "2999-12-31", "hasta": "2000-01-01"}).json()
    assert invertido["desde"] == "2000-01-01"
    # Fecha con formato raro: error claro
    assert c.get("/api/resumen", params={"desde": "ayer"}).status_code == 400


def test_inventario_valorizado_y_estado_critico():
    # El inventario se valoriza al COSTO de compra, no al precio de venta:
    # 2 unidades compradas a 30.000 valen 60.000 aunque se vendan a 50.000 cada una.
    _producto("Inventario caro", 50000, 2, categoria="Cecinas", stock_minimo=3, precio_compra=30000)
    r = c.get("/api/inventario", params={"orden": "valor"}).json()
    fila = next(f for f in r["filas"] if f["nombre"] == "Inventario caro")
    assert fila["valor"] == 60000
    assert fila["valor_venta"] == 100000
    assert fila["margen"] == 40000
    assert fila["estado"] == "critico"
    assert r["filas"][0]["valor"] >= fila["valor"]
    assert "Cecinas" in r["categorias"]
    filtrado = c.get("/api/inventario", params={"categoria": "Cecinas"}).json()
    assert all(f["categoria"] == "Cecinas" for f in filtrado["filas"])


def test_edicion_en_linea_cambia_precio_stock_y_minimo():
    p = _producto("Editable", 500, 4)
    r = c.patch(f"/api/productos/{p['id']}", json={"precio": 700, "stock": 9, "stock_minimo": 2,
                                                  "categoria": "Snacks"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["precio"], d["stock"], d["stock_minimo"], d["categoria"]) == (700, 9, 2, "Snacks")
    # El cambio de stock queda en movimientos
    assert any(m["motivo"] == "ajuste" for m in c.get("/api/movimientos", params={"producto_id": p["id"]}).json())
    # Un campo suelto no borra el resto
    d = c.patch(f"/api/productos/{p['id']}", json={"precio": 800}).json()
    assert (d["precio"], d["stock"], d["categoria"]) == (800, 9, "Snacks")
    assert c.patch("/api/productos/999999", json={"precio": 1}).status_code == 404


def test_importar_xlsx_del_dueno_con_tildes_y_preview():
    libro = Workbook()
    hoja = libro.active
    hoja.append(["Nombre", "Precio", "Stock", "Código", "Categoría", "Mínimo"])
    hoja.append(["Pan amasado", 1500, 12, "99001", "Panadería", 4])
    hoja.append(["Bebida cola 2L", "2.300", 8, "", "Bebidas", 3])
    datos = io.BytesIO()
    libro.save(datos)
    archivo = ("inventario.xlsx", datos.getvalue(),
               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    r = c.post("/api/importar/archivo", files={"archivo": archivo})
    assert r.status_code == 200, r.text
    assert r.json()["filas_validas"] == 2
    assert c.get("/api/productos", params={"buscar": "pan amasado"}).json() == []

    r = c.post("/api/importar/archivo", params={"aplicar": "true"}, files={"archivo": archivo})
    assert r.json()["creados"] == 2
    p = c.get("/api/productos", params={"buscar": "pan amasado"}).json()[0]
    assert p["precio"] == 1500 and p["categoria"] == "Panadería" and p["stock_minimo"] == 4
    cola = c.get("/api/productos", params={"buscar": "bebida cola"}).json()[0]
    assert cola["precio"] == 2300

    # Reimportar el mismo archivo actualiza, no duplica
    r = c.post("/api/importar/archivo", params={"aplicar": "true"}, files={"archivo": archivo})
    assert r.json()["creados"] == 0 and r.json()["actualizados"] == 2


def test_importar_csv_con_punto_y_coma():
    csv = "producto;valor;existencia\nQueso mantecoso;3.900;5\n"
    r = c.post("/api/importar", content=csv.encode(), params={"aplicar": "true"})
    assert r.json()["creados"] == 1
    p = c.get("/api/productos", params={"buscar": "queso mantecoso"}).json()[0]
    assert p["precio"] == 3900 and p["stock"] == 5


def test_exportar_inventario_es_una_planilla_legible():
    r = c.get("/api/exportar/inventario.xlsx")
    assert r.status_code == 200
    assert "spreadsheetml" in r.headers["content-type"]
    libro = load_workbook(io.BytesIO(r.content))
    hoja = libro.worksheets[0]
    assert [celda.value for celda in hoja[1]] == [
        "nombre", "precio", "costo", "stock", "codigo", "categoria", "stock_minimo", "unidad"]
    assert hoja.max_row > 1


def test_respaldos_crear_listar_y_descargar():
    r = c.post("/api/respaldos").json()
    assert r["ok"] and r["respaldo"]["archivo"].startswith("mercadito-")
    listado = c.get("/api/respaldos").json()["respaldos"]
    assert listado and listado[0]["archivo"] == r["respaldo"]["archivo"]
    descarga = c.get("/api/respaldos/descargar", params={"archivo": r["respaldo"]["archivo"]})
    assert descarga.status_code == 200 and descarga.content[:15] == b"SQLite format 3"
    # Nombres fuera de la carpeta de respaldos se rechazan
    assert c.get("/api/respaldos/descargar", params={"archivo": "../mercadito.db"}).status_code in (400, 404)


def test_restaurar_respaldo_devuelve_el_estado_anterior():
    previo = c.post("/api/respaldos").json()["respaldo"]["archivo"]
    _producto("Producto posterior al respaldo", 100, 1)
    assert c.get("/api/productos", params={"buscar": "posterior al respaldo"}).json()
    r = c.post("/api/respaldos/restaurar", json={"archivo": previo})
    assert r.status_code == 200, r.text
    assert r.json()["respaldo_previo"].startswith("mercadito-")
    assert c.get("/api/productos", params={"buscar": "posterior al respaldo"}).json() == []
    assert c.post("/api/respaldos/restaurar", json={"archivo": "otro.db"}).status_code == 400
