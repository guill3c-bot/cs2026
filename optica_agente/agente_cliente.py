"""Agente que atiende a los clientes por WhatsApp (la "secretaria")."""
import json
import logging

from . import claude, config, db, pedidos, whatsapp

log = logging.getLogger(__name__)

MAX_VUELTAS = 8


def sistema() -> str:
    info = config.info_negocio()
    return f"""Sos la secretaria virtual de {config.NOMBRE_OPTICA}, una óptica en Paraguay. Atendés a los clientes por WhatsApp.

Tu trabajo es tomar pedidos de lentes, juntar la información necesaria y registrarlos para que la óptica consulte el precio con el laboratorio. También respondés consultas sobre la óptica, informás el estado de los pedidos y registrás qué opción elige el cliente cuando recibe un presupuesto.

Estilo: español de Paraguay, tratando al cliente de "usted", cordial y breve, como un mensaje de WhatsApp. Una o dos preguntas por mensaje. Sin tablas ni listas largas; podés usar *negrita* de WhatsApp y algún emoji suelto (👓). Los precios van en guaraníes con puntos de miles (Gs. 450.000).

Cómo llegan los mensajes:
- La gente manda varios mensajes cortos seguidos ("Buen día", "Óptica verdad?", una foto...). Te llegan juntos: respondé todo en un solo mensaje.
- Los audios te llegan transcriptos y marcados con 🎤. Si dice que un audio no se pudo transcribir, pedí con amabilidad que lo escriba.
- Cada foto o PDF viene precedido por una etiqueta [Adjunto N]. Usá esos números en registrar_pedido.

Datos a reunir antes de registrar un pedido:
1. Receta: esfera, cilindro y eje de cada ojo (OD y OI), adición (Add) si es para cerca o multifocal, y distancia interpupilar (DIP) si figura. Casi siempre mandan una foto de la receta: leela, transcribí los valores en un mensaje corto y pedí que confirme. Si algo no se lee bien, preguntá; nunca inventes valores. Si la receta indica el tipo de lente (por ejemplo "multifocal"), confirmalo con el cliente.
2. Tipo de lente: monofocal, bifocal, multifocal (progresivo), ocupacional. Si duda, explicá en una frase (por ejemplo: el multifocal sirve para ver de lejos, a media distancia y de cerca con el mismo lente). Tratamientos como antirreflejo o filtro de luz azul (blue cut) se cotizan como opciones: no hace falta que el cliente elija antes de pedir precio.
3. Armazón: si trae el suyo (aceptá una foto) o quiere elegir uno en la óptica.
4. Nombre del cliente. Seguro médico y para cuándo lo necesita solo si surge; no es obligatorio preguntarlos.

Cuando tengas la receta confirmada, el tipo de lente y lo del armazón, llamá a registrar_pedido (no hace falta otro resumen si ya confirmó los valores). Después decile que le pasa el precio enseguida, en cuanto responda el laboratorio.

Reglas:
- Nunca des precios que no te haya dado la óptica: los precios salen del presupuesto que la óptica envía después de consultar al laboratorio.
- No des consejos médicos ni interpretes la graduación más allá de transcribirla. Ante dudas de salud visual, sugerí consultar con su oftalmólogo.
- Cuando el cliente responda a un presupuesto (lo vas a ver como mensaje enviado por la óptica), registrá su decisión con responder_presupuesto, indicando el número de opción si eligió una. Después indicale el monto de la seña y cómo pagarla, según la información de la óptica.
- Si preguntan algo que no está en la información de la óptica, o hay un reclamo, o piden hablar con una persona, usá derivar_a_humano y avisale que enseguida le responde alguien de la óptica. No inventes respuestas sobre cómo trabaja la óptica.

<informacion_de_la_optica>
{info or "(sin información cargada)"}
Seña para encargar: {config.SENA_PORCENTAJE:g}% del total.
</informacion_de_la_optica>
"""


_NUM = {"type": ["number", "null"]}
_OJO = {
    "type": "object",
    "properties": {"esfera": _NUM, "cilindro": _NUM, "eje": {"type": ["integer", "null"]}, "adicion": _NUM},
    "required": ["esfera", "cilindro", "eje", "adicion"],
    "additionalProperties": False,
}
_TXT = {"type": ["string", "null"]}
_IDS = {"type": "array", "items": {"type": "integer"}}

HERRAMIENTAS = [
    {
        "name": "registrar_pedido",
        "description": "Registra un pedido confirmado por el cliente y dispara la consulta de precio al laboratorio "
                       "(se le reenvía la foto de la receta). Campos desconocidos en null.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "cliente": {
                    "type": "object",
                    "properties": {"nombre": _TXT, "obra_social": _TXT, "fecha_deseada": _TXT},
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
                "adjuntos_receta": {**_IDS, "description": "Números de [Adjunto N] que son fotos de la receta."},
                "adjuntos_armazon": {**_IDS, "description": "Números de [Adjunto N] que son fotos del armazón."},
                "notas": _TXT,
            },
            "required": ["cliente", "receta", "lente", "armazon", "adjuntos_receta", "adjuntos_armazon", "notas"],
            "additionalProperties": False,
        },
    },
    {
        "name": "consultar_pedidos",
        "description": "Devuelve los últimos pedidos de este cliente con su estado y presupuesto.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "responder_presupuesto",
        "description": "Registra si el cliente acepta o no el presupuesto de un pedido y qué opción elige.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "pedido_id": {"type": "integer"},
                "acepta": {"type": "boolean"},
                "opcion": {"type": ["integer", "null"], "description": "Número de opción elegida (1, 2...), null si había una sola."},
                "comentario": _TXT,
            },
            "required": ["pedido_id", "acepta", "opcion", "comentario"],
            "additionalProperties": False,
        },
    },
    {
        "name": "derivar_a_humano",
        "description": "Avisa a la óptica que este cliente necesita que le responda una persona.",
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
        recetas = set(entrada.pop("adjuntos_receta"))
        armazones = set(entrada.pop("adjuntos_armazon"))
        pedido_id = db.crear_pedido(telefono, entrada["cliente"]["nombre"], entrada)
        adjuntos = db.asignar_adjuntos(sorted(recetas | armazones), telefono, pedido_id)
        entrada["_adjuntos"] = [{"id": a["id"], "es_receta": a["id"] in recetas} for a in adjuntos]
        db.actualizar_pedido(pedido_id, datos=json.dumps(entrada, ensure_ascii=False))
        pedidos.solicitar_precio(pedido_id)
        whatsapp.enviar(config.NUMERO_DUENIO,
                        f"🆕 Nuevo pedido (ya se consultó precio al proveedor)\n{pedidos.resumen_completo(db.obtener_pedido(pedido_id))}",
                        adjuntos)
        return json.dumps({"ok": True, "pedido_id": pedido_id, "estado": "consultando precio al laboratorio"})

    if nombre == "consultar_pedidos":
        lista = [
            {
                "pedido_id": p["id"],
                "estado": ESTADOS_LEGIBLES.get(p["estado"], p["estado"]),
                "presupuesto": [{"opcion": i, "descripcion": o["descripcion"], "precio": pedidos.formato_precio(o["precio"])}
                                for i, o in enumerate(p["opciones"], 1)] if p["estado"] in (db.COTIZADO, db.ACEPTADO) else None,
                "opcion_elegida": p["opcion_elegida"],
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
            return json.dumps({"ok": False, "error": f"El pedido está '{ESTADOS_LEGIBLES.get(pedido['estado'])}', no hay presupuesto pendiente."},
                              ensure_ascii=False)
        opciones = pedido["opciones"]
        if not entrada["acepta"]:
            db.actualizar_pedido(pedido["id"], estado=db.RECHAZADO_CLIENTE)
            texto = f"❌ El cliente NO aceptó el presupuesto del pedido #{pedido['id']}."
            if entrada.get("comentario"):
                texto += f"\nComentario: {entrada['comentario']}"
            whatsapp.enviar(config.NUMERO_DUENIO, texto)
            return json.dumps({"ok": True, "estado": ESTADOS_LEGIBLES[db.RECHAZADO_CLIENTE]}, ensure_ascii=False)

        n = entrada["opcion"] or 1
        if len(opciones) > 1 and not entrada["opcion"]:
            return json.dumps({"ok": False, "error": "Hay varias opciones: preguntale al cliente cuál elige."})
        if not 1 <= n <= max(len(opciones), 1):
            return json.dumps({"ok": False, "error": f"La opción {n} no existe."})
        elegida = opciones[n - 1] if opciones else {"descripcion": "Presupuesto", "precio": pedido["precio_venta"]}
        db.actualizar_pedido(pedido["id"], estado=db.ACEPTADO, precio_venta=elegida["precio"],
                             opcion_elegida=elegida["descripcion"])
        monto_sena = pedidos.sena(elegida["precio"]) if elegida["precio"] else None
        texto = (f"✅ El cliente ACEPTÓ el pedido #{pedido['id']}: {elegida['descripcion']} — "
                 f"{pedidos.formato_precio(elegida['precio'])} (seña {pedidos.formato_precio(monto_sena)}).")
        if entrada.get("comentario"):
            texto += f"\nComentario: {entrada['comentario']}"
        texto += "\nCuando llegue la seña, encargalo al laboratorio."
        whatsapp.enviar(config.NUMERO_DUENIO, f"{texto}\n\n{pedidos.resumen_completo(pedido)}")
        return json.dumps({"ok": True, "opcion": elegida["descripcion"], "total": pedidos.formato_precio(elegida["precio"]),
                           "sena": pedidos.formato_precio(monto_sena)}, ensure_ascii=False)

    if nombre == "derivar_a_humano":
        whatsapp.enviar(config.NUMERO_DUENIO,
                        f"🙋 El cliente {telefono} necesita atención: {entrada['motivo']}\n"
                        f"Respondele con *DECIR {telefono} texto*. Para que la secretaria no le conteste mientras "
                        f"lo atendés vos: *PAUSAR {telefono}*.")
        return json.dumps({"ok": True})

    return json.dumps({"ok": False, "error": f"Herramienta desconocida: {nombre}"})


def atender(telefono: str, texto: str, adjuntos: list[dict] | None = None) -> str:
    """Procesa los mensajes del cliente (ya agrupados) y devuelve la respuesta a enviarle."""
    mensajes = db.cargar_conversacion(telefono)

    contenido: list[dict] = []
    # Mensajes que la óptica le mandó por fuera del agente (presupuestos, mensajes tuyos)
    while mensajes and mensajes[-1].get("_nota_pendiente"):
        contenido.insert(0, {"type": "text", "text": mensajes.pop()["texto"]})
    for adj in adjuntos or []:
        bloque = whatsapp.bloque_para_claude(adj)
        if bloque:
            contenido += [{"type": "text", "text": f"[Adjunto {adj['id']}]"}, bloque]
    contenido.append({"type": "text", "text": texto or "(sin texto)"})
    mensajes.append({"role": "user", "content": contenido})

    respuesta = None
    for _ in range(MAX_VUELTAS):
        respuesta = claude.crear_mensaje(system=sistema(), messages=mensajes, tools=HERRAMIENTAS)
        mensajes.append({"role": "assistant", "content": claude.bloques_a_dicts(respuesta.content)})

        if respuesta.stop_reason == "pause_turn":
            continue
        usos = [b for b in respuesta.content if b.type == "tool_use"]
        if respuesta.stop_reason != "tool_use" or not usos:
            break
        resultados = []
        for uso in usos:
            try:
                salida = ejecutar_herramienta(telefono, uso.name, dict(uso.input))
                resultados.append({"type": "tool_result", "tool_use_id": uso.id, "content": salida})
            except Exception as e:  # el error vuelve a Claude para que lo maneje
                log.exception("Falló la herramienta %s", uso.name)
                resultados.append({"type": "tool_result", "tool_use_id": uso.id, "content": str(e), "is_error": True})
        mensajes.append({"role": "user", "content": resultados})

    db.guardar_conversacion(telefono, mensajes)
    return claude.texto_de(respuesta) if respuesta else ""
