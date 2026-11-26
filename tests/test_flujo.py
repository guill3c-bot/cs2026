"""Pruebas de punta a punta con un Claude falso (no usan la API ni Twilio)."""
import copy
import json
import os

import pytest

os.environ.update(MODO_PRUEBA="1", NUMERO_DUENIO="+595981000001", NUMERO_PROVEEDOR="+595981000002",
                  MARGEN_PORCENTAJE="50", REDONDEO="5000", VALIDAR_FIRMA_TWILIO="0",
                  URL_PUBLICA="https://optica.example", TRANSCRIPCION_API_KEY="")

from anthropic.types.beta import BetaMessage, BetaTextBlock, BetaToolUseBlock  # noqa: E402

from optica_agente import app, claude, config, db, whatsapp  # noqa: E402

CLIENTE = "+595983000111"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20

PEDIDO = {
    "cliente": {"nombre": "Juan Pérez", "obra_social": None, "fecha_deseada": None},
    "receta": {
        "od": {"esfera": -0.25, "cilindro": -1.0, "eje": 80, "adicion": 2.0},
        "oi": {"esfera": -0.25, "cilindro": -1.0, "eje": 80, "adicion": 2.0},
        "dip": None, "fecha_receta": "2/11/2024",
    },
    "lente": {"tipo": "multifocal", "material": None, "tratamientos": [], "color_o_filtro": None},
    "armazon": {"trae_propio": True, "descripcion": "negro con detalle verde"},
    "adjuntos_receta": [1],
    "adjuntos_armazon": [2],
    "notas": None,
}


def _msg(bloques, stop):
    return BetaMessage.model_construct(id="m", type="message", role="assistant", model=config.MODELO,
                                       content=bloques, stop_reason=stop, usage=None)


def texto(t):
    return _msg([BetaTextBlock(type="text", text=t)], "end_turn")


def herramienta(nombre, entrada, id_="tu_1"):
    return _msg([BetaToolUseBlock(type="tool_use", id=id_, name=nombre, input=entrada)], "tool_use")


def respuesta_proveedor(opciones, pedido_id=1):
    return texto(json.dumps({"cotizaciones": [{"pedido_id": pedido_id, "opciones": opciones, "disponible": True,
                                               "demora": "3 días", "observaciones": None}],
                             "mensaje_para_optica": None}))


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
    monkeypatch.setattr(config, "RUTA_ADJUNTOS", str(tmp_path / "adj"))
    monkeypatch.setattr(config, "RUTA_INFO_NEGOCIO", str(tmp_path / "no-existe.txt"))
    # Los adjuntos "se descargan" de memoria
    monkeypatch.setattr(whatsapp, "descargar_y_guardar", lambda tel, url, tipo: whatsapp.guardar(tel, PNG, tipo))
    db.inicializar()
    whatsapp.enviados.clear()
    whatsapp.fotos_enviadas.clear()
    f = ClaudeFalso()
    monkeypatch.setattr(claude, "cliente", f)
    return f


def enviados_a(numero):
    return [t for n, t in whatsapp.enviados if n == numero]


def registrar(falso):
    """El cliente manda varios mensajes seguidos con la receta y el armazón y se registra el pedido."""
    falso.guion = [herramienta("registrar_pedido", PEDIDO), texto("Le paso enseguida el precio!")]
    app.procesar_lote(CLIENTE, [
        {"texto": "Buen dia", "medios": []},
        {"texto": "Optica verdad", "medios": []},
        {"texto": "Quería pasar una receta a ver cuanto me alcanza", "medios": [("u1", "image/jpeg")]},
        {"texto": "Tengo el marco", "medios": [("u2", "image/jpeg")]},
    ])


def test_flujo_completo_con_opciones(falso):
    registrar(falso)
    # Los mensajes seguidos llegan juntos, con las fotos etiquetadas
    contenido = falso.llamadas[0]["messages"][0]["content"]
    assert [b["text"] for b in contenido if b["type"] == "text"][:2] == ["[Adjunto 1]", "[Adjunto 2]"]
    assert "Buen dia\nOptica verdad" in contenido[-1]["text"]
    # Al proveedor: datos técnicos + foto de la receta (no la del armazón), sin nombre del cliente
    consulta = enviados_a(config.NUMERO_PROVEEDOR)[0]
    assert "#1" in consulta and "Add +2.00" in consulta and "Juan" not in consulta
    fotos_proveedor = [u for n, us in whatsapp.fotos_enviadas if n == config.NUMERO_PROVEEDOR for u in us]
    assert len(fotos_proveedor) == 1 and db.adjunto_por_token(fotos_proveedor[0].rsplit("/", 1)[1])["id"] == 1
    assert enviados_a(CLIENTE)[-1] == "Le paso enseguida el precio!"

    # El proveedor responde con dos opciones
    falso.guion = [respuesta_proveedor([{"descripcion": "Multifocal Blue Cut", "costo": 360000},
                                        {"descripcion": "Multifocal Antirreflejo", "costo": 300000}])]
    app.procesar_lote(config.NUMERO_PROVEEDOR, [{"texto": "El 1: blue cut 360, AR 300. 3 días", "medios": []}])
    pedido = db.obtener_pedido(1)
    assert pedido["estado"] == db.PRECIO_RECIBIDO
    assert [o["precio"] for o in pedido["opciones"]] == [540000, 450000]
    aviso = enviados_a(config.NUMERO_DUENIO)[-1]
    assert "Gs. 540.000" in aviso and "OK 1" in aviso

    # Vos aprobás -> el cliente recibe ambas opciones
    app.procesar_lote(config.NUMERO_DUENIO, [{"texto": "ok 1", "medios": []}])
    presupuesto = enviados_a(CLIENTE)[-1]
    assert "Opción 1" in presupuesto and "Gs. 450.000" in presupuesto and "seña del 50%" in presupuesto

    # El cliente elige la opción 2
    falso.guion = [herramienta("responder_presupuesto", {"pedido_id": 1, "acepta": True, "opcion": 2, "comentario": None}, "tu_2"),
                   texto("Perfecto! La seña es Gs. 225.000.")]
    app.procesar_lote(CLIENTE, [{"texto": "El de antirreflejo nomas", "medios": []}])
    pedido = db.obtener_pedido(1)
    assert pedido["estado"] == db.ACEPTADO and pedido["precio_venta"] == 450000
    assert "seña Gs. 225.000" in enviados_a(config.NUMERO_DUENIO)[-1]
    # El agente vio el presupuesto en el historial, y el historial solo crece (append-only)
    ultimo_usuario = [m for m in falso.llamadas[-2]["messages"] if m["role"] == "user"][-1]
    assert "presupuesto" in ultimo_usuario["content"][0]["text"]
    assert falso.llamadas[-1]["messages"][: len(falso.llamadas[-2]["messages"])] == falso.llamadas[-2]["messages"]


def test_precio_manual_por_opcion_y_cancelar(falso):
    registrar(falso)
    falso.guion = [respuesta_proveedor([{"descripcion": "Blue Cut", "costo": 360000}, {"descripcion": "AR", "costo": None}])]
    app.procesar_lote(config.NUMERO_PROVEEDOR, [{"texto": "blue cut 360", "medios": []}])
    assert "todavía no tiene" in app.duenio.responder("OK 1")
    assert "Necesito 2" in app.duenio.responder("PRECIO 1 500000")
    app.duenio.responder("PRECIO 1 550.000 450k")
    assert [o["precio"] for o in db.obtener_pedido(1)["opciones"]] == [550000, 450000]
    app.duenio.responder("NO 1 sin stock")
    assert db.obtener_pedido(1)["estado"] == db.CANCELADO and "sin stock" in enviados_a(CLIENTE)[-1]


def test_pausar_y_decir(falso):
    registrar(falso)
    app.duenio.responder("PAUSAR 1")
    llamadas = len(falso.llamadas)
    app.procesar_lote(CLIENTE, [{"texto": "En qué parte de Asunción están?", "medios": []}])
    assert len(falso.llamadas) == llamadas  # la secretaria no respondió
    assert "Asunción están" in enviados_a(config.NUMERO_DUENIO)[-1]
    app.duenio.responder("DECIR 1 Brasil 620 casi Azara")
    assert enviados_a(CLIENTE)[-1] == "Brasil 620 casi Azara"
    app.duenio.responder("REANUDAR 1")
    falso.guion = [texto("De nada!")]
    app.procesar_lote(CLIENTE, [{"texto": "gracias", "medios": []}])
    # Lo que pasó durante la pausa le llega al agente como contexto
    ultimo = falso.llamadas[-1]["messages"][-1]["content"]
    assert "Brasil 620" in ultimo[0]["text"] and "Asunción están" in ultimo[0]["text"]


def test_audio_sin_transcripcion(falso):
    falso.guion = [texto("¿Me lo podría escribir?")]
    app.procesar_lote(CLIENTE, [{"texto": "", "medios": [("u", "audio/ogg")]}])
    assert "audio que no se pudo transcribir" in falso.llamadas[0]["messages"][0]["content"][-1]["text"]


def test_proveedor_sin_asignar(falso):
    registrar(falso)
    falso.guion = [texto(json.dumps({"cotizaciones": [], "mensaje_para_optica": "Pregunta si lo quieren digital"}))]
    app.procesar_lote(config.NUMERO_PROVEEDOR, [{"texto": "¿Lo quieren digital?", "medios": []}])
    assert db.obtener_pedido(1)["estado"] == db.ESPERANDO_PRECIO
    assert "digital" in enviados_a(config.NUMERO_DUENIO)[-1]


def test_webhook_agrupa_mensajes(falso, monkeypatch):
    lotes = []
    monkeypatch.setattr(config, "ESPERA_SEGUNDOS", 0.2)
    monkeypatch.setattr(app._ejecutor, "submit", lambda f, *a: lotes.append(a))
    cliente_web = app.app.test_client()
    for cuerpo in ("Buen dia", "Optica verdad"):
        r = cliente_web.post("/webhook", data={"From": f"whatsapp:{CLIENTE}", "Body": cuerpo, "NumMedia": "0"})
        assert r.status_code == 200
    import time
    time.sleep(0.5)
    assert len(lotes) == 1 and [i["texto"] for i in lotes[0][1]] == ["Buen dia", "Optica verdad"]


def test_sirve_adjuntos(falso):
    adj = whatsapp.guardar(CLIENTE, PNG, "image/png")
    assert app.app.test_client().get(f"/adjunto/{adj['token']}").data == PNG
    assert app.app.test_client().get("/adjunto/otro").status_code == 404
