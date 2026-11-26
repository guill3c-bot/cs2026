"""Prueba de punta a punta con un Claude falso (no usa la API ni Twilio)."""
import copy
import json
import os

import pytest

os.environ.update(MODO_PRUEBA="1", NUMERO_DUENIO="+541100000001", NUMERO_PROVEEDOR="+541100000002",
                  MARGEN_PORCENTAJE="50", REDONDEO="100", VALIDAR_FIRMA_TWILIO="0")

from anthropic.types.beta import BetaMessage, BetaTextBlock, BetaToolUseBlock  # noqa: E402

from optica_agente import app, claude, config, db, whatsapp  # noqa: E402

CLIENTE = "+541199998888"

PEDIDO = {
    "cliente": {"nombre": "Ana Pérez", "obra_social": "OSDE", "fecha_deseada": "antes del 15/12"},
    "receta": {
        "od": {"esfera": -2.0, "cilindro": -0.75, "eje": 180, "adicion": None},
        "oi": {"esfera": -1.75, "cilindro": -0.5, "eje": 170, "adicion": None},
        "dip": 62, "fecha_receta": None,
    },
    "lente": {"tipo": "monofocal", "material": "policarbonato", "tratamientos": ["antirreflejo"], "color_o_filtro": None},
    "armazon": {"trae_propio": True, "descripcion": None},
    "notas": None,
}


def _msg(bloques, stop):
    return BetaMessage.model_construct(id="m", type="message", role="assistant", model=config.MODELO,
                                       content=bloques, stop_reason=stop, usage=None)


def texto(t):
    return _msg([BetaTextBlock(type="text", text=t)], "end_turn")


def herramienta(nombre, entrada, id_="tu_1"):
    return _msg([BetaToolUseBlock(type="tool_use", id=id_, name=nombre, input=entrada)], "tool_use")


class ClaudeFalso:
    def __init__(self):
        self.guion, self.llamadas = [], []
        self.beta = self
        self.messages = self

    def create(self, **params):
        self.llamadas.append(copy.deepcopy(params))
        return self.guion.pop(0)


@pytest.fixture
def falso(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUTA_DB", str(tmp_path / "t.db"))
    db.inicializar()
    whatsapp.enviados.clear()
    f = ClaudeFalso()
    monkeypatch.setattr(claude, "cliente", f)
    return f


def enviados_a(numero):
    return [t for n, t in whatsapp.enviados if n == numero]


def test_flujo_completo(falso):
    # 1. El cliente confirma el pedido -> se registra y se consulta al proveedor
    falso.guion = [herramienta("registrar_pedido", PEDIDO), texto("¡Listo Ana! Consulto el precio y te aviso.")]
    app.despachar(CLIENTE, "Sí, está todo bien", [])
    assert db.obtener_pedido(1)["estado"] == db.ESPERANDO_PRECIO
    consulta = enviados_a(config.NUMERO_PROVEEDOR)[0]
    assert "#1" in consulta and "-2.00" in consulta and "Ana" not in consulta  # sin datos personales
    assert "Consulto el precio" in enviados_a(CLIENTE)[-1]

    # 2. El proveedor responde -> se extrae el precio y se pide aprobación al dueño
    falso.guion = [texto(json.dumps({"cotizaciones": [{"pedido_id": 1, "precio": 30000, "disponible": True,
                                                       "demora": "5 días", "observaciones": None}],
                                     "mensaje_para_optica": None}))]
    app.despachar(config.NUMERO_PROVEEDOR, "El 1 sale 30 mil, 5 días", [])
    pedido = db.obtener_pedido(1)
    assert pedido["estado"] == db.PRECIO_RECIBIDO and pedido["costo"] == 30000 and pedido["precio_venta"] == 45000
    assert "OK 1" in enviados_a(config.NUMERO_DUENIO)[-1]
    assert falso.llamadas[-1]["output_config"]["format"]["type"] == "json_schema"

    # 3. El dueño aprueba -> el cliente recibe el presupuesto
    app.despachar(config.NUMERO_DUENIO, "ok 1", [])
    assert db.obtener_pedido(1)["estado"] == db.COTIZADO
    assert "$45.000" in enviados_a(CLIENTE)[-1]

    # 4. El cliente acepta -> el agente ve el presupuesto en el historial y avisa al dueño
    falso.guion = [herramienta("responder_presupuesto", {"pedido_id": 1, "acepta": True, "comentario": None}, "tu_2"),
                   texto("¡Genial! Lo encargamos.")]
    app.despachar(CLIENTE, "Sí, dale", [])
    assert db.obtener_pedido(1)["estado"] == db.ACEPTADO
    assert "ACEPTÓ" in enviados_a(config.NUMERO_DUENIO)[-1]
    ultimo_usuario = [m for m in falso.llamadas[-2]["messages"] if m["role"] == "user"][-1]
    assert "presupuesto" in ultimo_usuario["content"][0]["text"]
    # El historial se reenvía completo y en orden (append-only)
    assert falso.llamadas[-1]["messages"][: len(falso.llamadas[-2]["messages"])] == falso.llamadas[-2]["messages"]


def test_precio_manual_y_cancelar(falso):
    falso.guion = [herramienta("registrar_pedido", PEDIDO), texto("ok")]
    app.despachar(CLIENTE, "confirmo", [])
    app.despachar(config.NUMERO_DUENIO, "PRECIO 1 $52.500", [])
    assert db.obtener_pedido(1)["precio_venta"] == 52500
    assert "$52.500" in enviados_a(CLIENTE)[-1]
    app.despachar(config.NUMERO_DUENIO, "NO 1 sin stock del material", [])
    assert db.obtener_pedido(1)["estado"] == db.CANCELADO
    assert "sin stock" in enviados_a(CLIENTE)[-1]


def test_mensaje_proveedor_sin_asignar(falso):
    falso.guion = [herramienta("registrar_pedido", PEDIDO), texto("ok")]
    app.despachar(CLIENTE, "confirmo", [])
    falso.guion = [texto(json.dumps({"cotizaciones": [], "mensaje_para_optica": "Pregunta si el cliente quiere tallado digital"}))]
    app.despachar(config.NUMERO_PROVEEDOR, "¿Lo quieren digital?", [])
    assert db.obtener_pedido(1)["estado"] == db.ESPERANDO_PRECIO
    assert "tallado digital" in enviados_a(config.NUMERO_DUENIO)[-1]


def test_webhook_responde_rapido(falso, monkeypatch):
    llamado = []
    monkeypatch.setattr(app._ejecutor, "submit", lambda *a: llamado.append(a))
    r = app.app.test_client().post("/webhook", data={"From": f"whatsapp:{CLIENTE}", "Body": "hola", "NumMedia": "0"})
    assert r.status_code == 200 and llamado[0][1:] == (CLIENTE, "hola", [])
