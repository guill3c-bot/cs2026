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
    opciones TEXT,
    opcion_elegida TEXT,
    creado TEXT NOT NULL,
    actualizado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conversaciones (
    telefono TEXT PRIMARY KEY,
    mensajes TEXT NOT NULL,
    actualizado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS adjuntos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telefono TEXT NOT NULL,
    tipo TEXT NOT NULL,
    ruta TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    pedido_id INTEGER,
    creado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pausas (
    telefono TEXT PRIMARY KEY,
    desde TEXT NOT NULL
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
        # Bases creadas con una versión anterior
        columnas = {f["name"] for f in con.execute("PRAGMA table_info(pedidos)")}
        for col in ("opciones", "opcion_elegida"):
            if col not in columnas:
                con.execute(f"ALTER TABLE pedidos ADD COLUMN {col} TEXT")


def _fila_a_pedido(fila: sqlite3.Row | None) -> dict | None:
    if fila is None:
        return None
    pedido = dict(fila)
    pedido["datos"] = json.loads(pedido["datos"])
    pedido["opciones"] = json.loads(pedido["opciones"]) if pedido.get("opciones") else []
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
    if "opciones" in campos:
        campos["opciones"] = json.dumps(campos["opciones"], ensure_ascii=False)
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


# ---------- Adjuntos (fotos de recetas, armazones, listas de precios) ----------

def guardar_adjunto(telefono: str, tipo: str, ruta: str, token: str) -> int:
    with conexion() as con:
        cur = con.execute(
            "INSERT INTO adjuntos (telefono, tipo, ruta, token, creado) VALUES (?, ?, ?, ?, ?)",
            (telefono, tipo, ruta, token, _ahora()),
        )
        return cur.lastrowid


def obtener_adjunto(adjunto_id: int) -> dict | None:
    with conexion() as con:
        fila = con.execute("SELECT * FROM adjuntos WHERE id = ?", (adjunto_id,)).fetchone()
    return dict(fila) if fila else None


def adjunto_por_token(token: str) -> dict | None:
    with conexion() as con:
        fila = con.execute("SELECT * FROM adjuntos WHERE token = ?", (token,)).fetchone()
    return dict(fila) if fila else None


def asignar_adjuntos(ids: list[int], telefono: str, pedido_id: int) -> list[dict]:
    """Asocia adjuntos del cliente a un pedido; ignora ids que no son de ese cliente."""
    asignados = []
    for i in ids:
        adj = obtener_adjunto(i)
        if adj and adj["telefono"] == telefono:
            with conexion() as con:
                con.execute("UPDATE adjuntos SET pedido_id = ? WHERE id = ?", (pedido_id, i))
            asignados.append(adj)
    return asignados


# ---------- Pausas (cuando atendés vos personalmente a un cliente) ----------

def pausar(telefono: str) -> None:
    with conexion() as con:
        con.execute("INSERT OR REPLACE INTO pausas (telefono, desde) VALUES (?, ?)", (telefono, _ahora()))


def reanudar(telefono: str) -> None:
    with conexion() as con:
        con.execute("DELETE FROM pausas WHERE telefono = ?", (telefono,))


def esta_pausado(telefono: str) -> bool:
    with conexion() as con:
        return con.execute("SELECT 1 FROM pausas WHERE telefono = ?", (telefono,)).fetchone() is not None
