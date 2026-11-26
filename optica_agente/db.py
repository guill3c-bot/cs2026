"""Persistencia en SQLite: pedidos y conversaciones."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import config

# Estados de un pedido
ESPERANDO_PRECIO = "esperando_precio"      # se consultó al proveedor
PRECIO_RECIBIDO = "precio_recibido"        # el proveedor respondió, falta tu aprobación
COTIZADO = "cotizado"                      # se le envió el presupuesto al cliente
ACEPTADO = "aceptado"                      # el cliente aceptó
RECHAZADO_CLIENTE = "rechazado_cliente"    # el cliente no aceptó
CANCELADO = "cancelado"                    # lo cancelaste vos

ESTADOS_ABIERTOS = (ESPERANDO_PRECIO, PRECIO_RECIBIDO, COTIZADO)

ESQUEMA = """
CREATE TABLE IF NOT EXISTS pedidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telefono TEXT NOT NULL,
    nombre TEXT,
    datos TEXT NOT NULL,
    estado TEXT NOT NULL,
    costo REAL,
    precio_venta REAL,
    demora TEXT,
    nota_proveedor TEXT,
    creado TEXT NOT NULL,
    actualizado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conversaciones (
    telefono TEXT PRIMARY KEY,
    mensajes TEXT NOT NULL,
    actualizado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mensajes_proveedor (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    texto TEXT NOT NULL,
    recibido TEXT NOT NULL
);
"""


def _ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


@contextmanager
def conexion():
    con = sqlite3.connect(config.RUTA_DB, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def inicializar() -> None:
    with conexion() as con:
        con.executescript(ESQUEMA)


def _fila_a_pedido(fila: sqlite3.Row | None) -> dict | None:
    if fila is None:
        return None
    pedido = dict(fila)
    pedido["datos"] = json.loads(pedido["datos"])
    return pedido


# ---------- Pedidos ----------

def crear_pedido(telefono: str, nombre: str | None, datos: dict) -> int:
    with conexion() as con:
        cur = con.execute(
            "INSERT INTO pedidos (telefono, nombre, datos, estado, creado, actualizado)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (telefono, nombre, json.dumps(datos, ensure_ascii=False), ESPERANDO_PRECIO, _ahora(), _ahora()),
        )
        return cur.lastrowid


def obtener_pedido(pedido_id: int) -> dict | None:
    with conexion() as con:
        return _fila_a_pedido(con.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone())


def pedidos_de(telefono: str) -> list[dict]:
    with conexion() as con:
        filas = con.execute(
            "SELECT * FROM pedidos WHERE telefono = ? ORDER BY id DESC LIMIT 10", (telefono,)
        ).fetchall()
    return [_fila_a_pedido(f) for f in filas]


def pedidos_por_estado(*estados: str) -> list[dict]:
    marcas = ",".join("?" * len(estados))
    with conexion() as con:
        filas = con.execute(
            f"SELECT * FROM pedidos WHERE estado IN ({marcas}) ORDER BY id", estados
        ).fetchall()
    return [_fila_a_pedido(f) for f in filas]


def actualizar_pedido(pedido_id: int, **campos) -> None:
    if not campos:
        return
    campos["actualizado"] = _ahora()
    asignaciones = ", ".join(f"{k} = ?" for k in campos)
    with conexion() as con:
        con.execute(f"UPDATE pedidos SET {asignaciones} WHERE id = ?", (*campos.values(), pedido_id))


# ---------- Conversaciones con clientes ----------

def cargar_conversacion(telefono: str) -> list[dict]:
    """Devuelve el historial (formato Messages API). Si está vencido, arranca vacío."""
    with conexion() as con:
        fila = con.execute("SELECT * FROM conversaciones WHERE telefono = ?", (telefono,)).fetchone()
    if fila is None:
        return []
    actualizado = datetime.fromisoformat(fila["actualizado"])
    if datetime.now() - actualizado > timedelta(days=config.DIAS_CONVERSACION):
        return []
    return json.loads(fila["mensajes"])


def guardar_conversacion(telefono: str, mensajes: list[dict]) -> None:
    with conexion() as con:
        con.execute(
            "INSERT INTO conversaciones (telefono, mensajes, actualizado) VALUES (?, ?, ?)"
            " ON CONFLICT(telefono) DO UPDATE SET mensajes = excluded.mensajes, actualizado = excluded.actualizado",
            (telefono, json.dumps(mensajes, ensure_ascii=False), _ahora()),
        )


def registrar_mensaje_proveedor(texto: str) -> None:
    with conexion() as con:
        con.execute("INSERT INTO mensajes_proveedor (texto, recibido) VALUES (?, ?)", (texto, _ahora()))
