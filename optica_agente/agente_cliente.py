"""Agente que atiende a los clientes por WhatsApp (la "secretaria")."""
import json
import logging

from . import claude, config, db, pedidos, whatsapp

log = logging.getLogger(__name__)

MAX_VUELTAS = 8

SISTEMA = f"""Sos la secretaria virtual de {config.NOMBRE_OPTICA}, una óptica. Atendés a los clientes por WhatsApp.

Tu trabajo es tomar pedidos de anteojos y lentes, juntar toda la información necesaria y registrarlos para que la óptica consulte el precio con el laboratorio. También informás el estado de los pedidos y registrás si el cliente acepta un presupuesto.

Estilo: español rioplatense, cordial y breve, como un mensaje de WhatsApp. Hacé pocas preguntas por mensaje (agrupalas de a 2 o 3). No uses tablas ni markdown complejo; podés usar *negrita* de WhatsApp.

Datos a reunir antes de registrar un pedido:
1. Receta: esfera, cilindro y eje de cada ojo (OD y OI), adición si es para cerca o multifocal, y distancia interpupilar (DIP) si la tiene. Si el cliente manda una foto de la receta, leela, transcribí los valores y pedile que los confirme antes de registrar. Si algo no se lee bien, preguntá; nunca inventes valores.
2. Tipo de lente: monofocal, bifocal, multifocal/progresivo, ocupacional, etc.; material si tiene preferencia (orgánico, policarbonato, alto índice) y tratamientos (antirreflejo, filtro azul, fotocromático, polarizado...). Si no sabe, ofrecé las opciones en una frase y anotá "a recomendar por la óptica".
3. Armazón: si trae el suyo o quiere elegir uno en la óptica (y cuál, si ya lo vio).
4. Datos del cliente: nombre y apellido, obra social o prepaga (si tiene) y para cuándo lo necesita.

Cuando tengas todo, hacé un resumen corto y pedí confirmación. Con la confirmación, llamá a registrar_pedido. Después avisale que estás consultando el precio con el laboratorio y que le escribís apenas lo tengas.

Reglas:
- No des precios ni plazos por tu cuenta: los precios los define la óptica después de consultar al laboratorio.
- No des consejos médicos ni interpretes la graduación más allá de transcribirla. Ante dudas de salud visual, sugerí consultar con su oftalmólogo.
- Si el cliente responde a un presupuesto que se le envió (lo vas a ver como mensaje enviado automáticamente), registrá su decisión con responder_presupuesto.
- Si piden algo que no podés resolver (reclamos, turnos, cambios, hablar con una persona), usá derivar_a_humano y avisale que alguien de la óptica le va a escribir.
- Horario de atención: {config.HORARIO}.
"""

_NUM = {"type": ["number", "null"]}
_OJO = {
    "type": "object",
    "properties": {"esfera": _NUM, "cilindro": _NUM, "eje": {"type": ["integer", "null"]}, "adicion": _NUM},
    "required": ["esfera", "cilindro", "eje", "adicion"],
    "additionalProperties": False,
}
_TXT = {"type": ["string", "null"]}

HERRAMIENTAS = [
    {
        "name": "registrar_pedido",
        "description": "Registra un pedido confirmado por el cliente y dispara la consulta de precio al laboratorio. "
                       "Usar solo cuando el cliente confirmó el resumen. Campos desconocidos en null.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente": {
                    "type": "object",
                    "properties": {"nombre": {"type": "string"}, "obra_social": _TXT, "fecha_deseada": _TXT},
                    "required": ["nombre", "obra_social", "fecha_deseada"],
                    "additionalProperties": False,
                },
                "receta": {
                    "type": "object",
                    "properties": {"od": _OJO, "oi": _OJO, "dip": _NUM, "fecha_receta": _TXT},
                    "required": ["od", "oi", "dip", "fecha_receta"],
                    "additionalProperties": False,
                },
                "lente": {
                    "type": "object",
                    "properties": {
                        "tipo": {"type": "string", "description": "monofocal, bifocal, multifocal, ocupacional..."},
                        "material": _TXT,
                        "tratamientos": {"type": "array", "items": {"type": "string"}},
                        "color_o_filtro": _TXT,
                    },
                    "required": ["tipo", "material", "tratamientos", "color_o_filtro"],
                    "additionalProperties": False,
                },
                "armazon": {
                    "type": "object",
                    "properties": {"trae_propio": {"type": "boolean"}, "descripcion": _TXT},
                    "required": ["trae_propio", "descripcion"],
                    "additionalProperties": False,
                },
                "notas": _TXT,
            },
            "required": ["cliente", "receta", "lente", "armazon", "notas"],
            "additionalProperties": False,
        },
    },
    {
        "name": "consultar_pedidos",
        "description": "Devuelve los últimos pedidos de este cliente con su estado.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "responder_presupuesto",
        "description": "Registra si el cliente acepta o no el presupuesto enviado para un pedido.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"pedido_id": {"type": "integer"}, "acepta": {"type": "boolean"}, "comentario": _TXT},
            "required": ["pedido_id", "acepta", "comentario"],
            "additionalProperties": False,
        },
    },
    {
        "name": "derivar_a_humano",
        "description": "Avisa a la óptica que este cliente necesita atención de una persona.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"motivo": {"type": "string"}},
            "required": ["motivo"],
            "additionalProperties": False,
        },
    },
]

ESTADOS_LEGIBLES = {
    db.ESPERANDO_PRECIO: "consultando precio con el laboratorio",
    db.PRECIO_RECIBIDO: "precio en revisión por la óptica",
    db.COTIZADO: "presupuesto enviado, esperando respuesta del cliente",
    db.ACEPTADO: "confirmado, en preparación",
    db.RECHAZADO_CLIENTE: "presupuesto no aceptado",
    db.CANCELADO: "cancelado",
}


def ejecutar_herramienta(telefono: str, nombre: str, entrada: dict) -> str:
    if nombre == "registrar_pedido":
        pedido_id = db.crear_pedido(telefono, entrada["cliente"]["nombre"], entrada)
        pedidos.solicitar_precio(pedido_id)
        whatsapp.enviar(config.NUMERO_DUENIO,
                        f"🆕 Nuevo pedido (ya se consultó precio al proveedor)\n{pedidos.resumen_completo(db.obtener_pedido(pedido_id))}")
        return json.dumps({"ok": True, "pedido_id": pedido_id, "estado": "consultando precio al laboratorio"})

    if nombre == "consultar_pedidos":
        lista = [
            {
                "pedido_id": p["id"],
                "estado": ESTADOS_LEGIBLES.get(p["estado"], p["estado"]),
                "precio": p["precio_venta"] if p["estado"] in (db.COTIZADO, db.ACEPTADO) else None,
                "demora": p["demora"],
                "creado": p["creado"],
                "resumen": pedidos.resumen_tecnico(p["datos"]),
            }
            for p in db.pedidos_de(telefono)
        ]
        return json.dumps(lista or "El cliente no tiene pedidos registrados.", ensure_ascii=False)

    if nombre == "responder_presupuesto":
        pedido = db.obtener_pedido(entrada["pedido_id"])
        if not pedido or pedido["telefono"] != telefono:
            return json.dumps({"ok": False, "error": "No existe ese pedido para este cliente."})
        if pedido["estado"] != db.COTIZADO:
            return json.dumps({"ok": False, "error": f"El pedido está en estado '{ESTADOS_LEGIBLES.get(pedido['estado'])}', no hay presupuesto pendiente."})
        estado = db.ACEPTADO if entrada["acepta"] else db.RECHAZADO_CLIENTE
        db.actualizar_pedido(pedido["id"], estado=estado)
        icono, verbo = ("✅", "ACEPTÓ") if entrada["acepta"] else ("❌", "NO aceptó")
        texto = f"{icono} El cliente {verbo} el presupuesto del pedido #{pedido['id']} ({pedidos.formato_precio(pedido['precio_venta'])})."
        if entrada.get("comentario"):
            texto += f"\nComentario: {entrada['comentario']}"
        if entrada["acepta"]:
            texto += "\nHay que encargarlo al laboratorio y coordinar seña/entrega."
        whatsapp.enviar(config.NUMERO_DUENIO, f"{texto}\n\n{pedidos.resumen_completo(pedido)}")
        return json.dumps({"ok": True, "estado": ESTADOS_LEGIBLES[estado]}, ensure_ascii=False)

    if nombre == "derivar_a_humano":
        whatsapp.enviar(config.NUMERO_DUENIO, f"🙋 El cliente {telefono} necesita atención: {entrada['motivo']}")
        return json.dumps({"ok": True})

    return json.dumps({"ok": False, "error": f"Herramienta desconocida: {nombre}"})


def atender(telefono: str, texto: str, adjuntos: list[dict] | None = None) -> str:
    """Procesa un mensaje del cliente y devuelve la respuesta a enviarle."""
    mensajes = db.cargar_conversacion(telefono)

    contenido: list[dict] = []
    # Mensajes que la óptica le mandó por fuera del agente (p. ej. presupuestos)
    while mensajes and mensajes[-1].get("_nota_pendiente"):
        contenido.insert(0, {"type": "text", "text": mensajes.pop()["texto"]})
    contenido += adjuntos or []
    contenido.append({"type": "text", "text": texto or "(el cliente envió un adjunto sin texto)"})
    mensajes.append({"role": "user", "content": contenido})

    respuesta = None
    for _ in range(MAX_VUELTAS):
        respuesta = claude.crear_mensaje(system=SISTEMA, messages=mensajes, tools=HERRAMIENTAS)
        mensajes.append({"role": "assistant", "content": claude.bloques_a_dicts(respuesta.content)})

        if respuesta.stop_reason == "pause_turn":
            continue
        usos = [b for b in respuesta.content if b.type == "tool_use"]
        if respuesta.stop_reason != "tool_use" or not usos:
            break
        resultados = []
        for uso in usos:
            try:
                salida = ejecutar_herramienta(telefono, uso.name, uso.input)
                resultados.append({"type": "tool_result", "tool_use_id": uso.id, "content": salida})
            except Exception as e:  # el error vuelve a Claude para que lo maneje
                log.exception("Falló la herramienta %s", uso.name)
                resultados.append({"type": "tool_result", "tool_use_id": uso.id, "content": str(e), "is_error": True})
        mensajes.append({"role": "user", "content": resultados})

    db.guardar_conversacion(telefono, mensajes)
    return claude.texto_de(respuesta) if respuesta else ""
