"""Procesa las respuestas del proveedor/laboratorio y extrae los precios."""
import json
import logging

from . import claude, config, db, pedidos, whatsapp

log = logging.getLogger(__name__)

SISTEMA = """Analizás mensajes de WhatsApp que un laboratorio óptico le envía a una óptica, en respuesta a consultas de precio.
Cada consulta se identificó con un número de pedido (#N). Recibís la lista de pedidos que esperan precio y el mensaje del proveedor.

Para cada precio que el mensaje informe, indicá a qué pedido corresponde:
- Si menciona el número (#12, "pedido 12", "el 12"), usalo.
- Si no lo menciona y hay un solo pedido pendiente, o la descripción coincide claramente con uno, asignalo a ese.
- Si no podés determinarlo con seguridad, dejá pedido_id en null.
Los precios son en guaraníes y son el costo para la óptica. Interpretá formatos como "450.000", "450 mil", "450k" o "Gs. 450.000" como 450000.
Si da varias opciones para un mismo pedido (por ejemplo blue cut y antirreflejo, distintos materiales o marcas), devolvé cada una como una opción con una descripción corta y clara para el cliente ("Multifocal con filtro azul (Blue Cut)").
Si el proveedor manda una foto (lista de precios, captura), leela también.
Si el mensaje no trae precios (un saludo, una pregunta, falta de stock), devolvé cotizaciones vacía y explicá en mensaje_para_optica."""

FORMATO = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {
            "cotizaciones": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "pedido_id": {"type": ["integer", "null"]},
                        "opciones": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {"descripcion": {"type": "string"}, "costo": {"type": ["number", "null"]}},
                                "required": ["descripcion", "costo"],
                                "additionalProperties": False,
                            },
                        },
                        "disponible": {"type": "boolean"},
                        "demora": {"type": ["string", "null"]},
                        "observaciones": {"type": ["string", "null"]},
                    },
                    "required": ["pedido_id", "opciones", "disponible", "demora", "observaciones"],
                    "additionalProperties": False,
                },
            },
            "mensaje_para_optica": {
                "type": ["string", "null"],
                "description": "Resumen para la óptica si el mensaje pide algo, trae una duda o no se pudo asignar.",
            },
        },
        "required": ["cotizaciones", "mensaje_para_optica"],
        "additionalProperties": False,
    },
}


def procesar(texto: str, adjuntos: list[dict] | None = None) -> None:
    adjuntos = adjuntos or []
    db.registrar_mensaje_proveedor(texto)
    pendientes = db.pedidos_por_estado(db.ESPERANDO_PRECIO)
    if not pendientes:
        whatsapp.enviar(config.NUMERO_DUENIO, f"📩 Mensaje del proveedor (no hay pedidos esperando precio):\n{texto}", adjuntos)
        return

    lista = "\n\n".join(f"#{p['id']}:\n{pedidos.resumen_tecnico(p['datos'])}" for p in pendientes)
    respuesta = claude.crear_mensaje(
        system=SISTEMA,
        messages=[{
            "role": "user",
            "content": [b for b in map(whatsapp.bloque_para_claude, adjuntos) if b] + [{
                "type": "text",
                "text": f"<pedidos_pendientes>\n{lista}\n</pedidos_pendientes>\n\n<mensaje_proveedor>\n{texto}\n</mensaje_proveedor>",
            }],
        }],
        formato=FORMATO,
    )
    resultado = claude.json_de(respuesta)
    log.info("Respuesta del proveedor interpretada: %s", json.dumps(resultado, ensure_ascii=False))

    ids_pendientes = {p["id"] for p in pendientes}
    sin_asignar = []
    for c in resultado["cotizaciones"]:
        if c["pedido_id"] in ids_pendientes:
            nota = c["observaciones"]
            if not c["disponible"]:
                nota = "NO DISPONIBLE. " + (nota or "")
            pedidos.precio_recibido(c["pedido_id"], c["opciones"], c["demora"], nota)
            ids_pendientes.discard(c["pedido_id"])
        else:
            sin_asignar.append(c)

    if sin_asignar or resultado["mensaje_para_optica"]:
        aviso = ["📩 *Mensaje del proveedor que necesita tu revisión*", texto]
        if resultado["mensaje_para_optica"]:
            aviso.append(f"\nResumen: {resultado['mensaje_para_optica']}")
        if sin_asignar:
            aviso.append("\nPrecios que no pude asignar a un pedido: " + "; ".join(
                f"{o['descripcion']} {pedidos.formato_precio(o['costo'])}" for c in sin_asignar for o in c["opciones"]))
            aviso.append("Podés cargarlo a mano con *PRECIO <pedido> <monto>*.")
        whatsapp.enviar(config.NUMERO_DUENIO, "\n".join(aviso), adjuntos)
