"""Comandos que el dueño de la óptica envía por WhatsApp."""
import re

from . import config, db, pedidos, whatsapp

AYUDA = """Comandos:
• *OK 12* — envía al cliente los precios sugeridos del pedido 12
• *PRECIO 12 550000 450000* — envía esos precios (uno por opción, en orden)
• *NO 12 motivo* — cancela el pedido y le avisa al cliente
• *REENVIAR 12* — vuelve a pedir precio al proveedor
• *PEDIDOS* — lista los pedidos abiertos
• *VER 12* — detalle de un pedido
• *DECIR 12 texto* (o *DECIR +595... texto*) — le escribe al cliente
• *PAUSAR 12* / *REANUDAR 12* — la secretaria deja de / vuelve a responderle a ese cliente
  (mientras está pausado, te reenvío lo que escriba)"""


def _monto(texto: str) -> float:
    limpio = texto.lower().replace("gs", "").replace(".", "").replace("$", "").strip()
    if limpio.endswith("k"):
        return float(limpio[:-1]) * 1000
    if limpio.endswith("mil"):
        return float(limpio[:-3]) * 1000
    return float(limpio.replace(",", "."))


def procesar(texto: str) -> None:
    whatsapp.enviar(config.NUMERO_DUENIO, responder(texto))


def _telefono(referencia: str) -> str | None:
    """Acepta un número de pedido (12, #12) o un teléfono (+595...)."""
    referencia = referencia.strip()
    if referencia.startswith("+"):
        return referencia
    pedido = db.obtener_pedido(int(referencia.lstrip("#"))) if referencia.lstrip("#").isdigit() else None
    return pedido["telefono"] if pedido else None


def responder(texto: str) -> str:
    t = texto.strip()
    if re.match(r"(?i)^pedidos\b", t):
        abiertos = db.pedidos_por_estado(*db.ESTADOS_ABIERTOS)
        if not abiertos:
            return "No hay pedidos abiertos."
        return "\n".join(f"#{p['id']} {p['nombre'] or p['telefono']} — {p['estado']}" for p in abiertos)

    m = re.match(r"(?i)^(decir|pausar|reanudar)\s+(\+?#?\d+)\s*(.*)$", t, re.S)
    if m:
        comando, ref, resto = m.group(1).lower(), m.group(2), m.group(3).strip()
        telefono = _telefono(ref)
        if not telefono:
            return f"No encontré a quién corresponde {ref}."
        if comando == "pausar":
            db.pausar(telefono)
            return f"⏸️ La secretaria no le va a responder a {telefono}. Te reenvío lo que escriba. *REANUDAR {ref}* para volver."
        if comando == "reanudar":
            db.reanudar(telefono)
            return f"▶️ La secretaria vuelve a atender a {telefono}."
        if not resto:
            return "Falta el texto. Ejemplo: *DECIR 12 Ya está listo, puede pasar a retirar*"
        whatsapp.enviar(telefono, resto)
        pedidos.anotar_en_conversacion(telefono, resto, autor="la óptica (una persona)")
        return f"Enviado a {telefono}."

    m = re.match(r"(?i)^(ok|precio|no|reenviar|ver)\s+#?(\d+)\s*(.*)$", t, re.S)
    if not m:
        return AYUDA

    comando, pedido_id, resto = m.group(1).lower(), int(m.group(2)), m.group(3).strip()
    pedido = db.obtener_pedido(pedido_id)
    if not pedido:
        return f"No encontré el pedido #{pedido_id}."

    if comando == "ver":
        extra = f"\nEstado: {pedido['estado']}"
        for i, o in enumerate(pedido["opciones"], 1):
            extra += f"\n{i}) {o['descripcion']}: costo {pedidos.formato_precio(o['costo'])}, precio {pedidos.formato_precio(o['precio'])}"
        if pedido["opcion_elegida"]:
            extra += f"\nEligió: {pedido['opcion_elegida']} — {pedidos.formato_precio(pedido['precio_venta'])}"
        return pedidos.resumen_completo(pedido) + extra

    if comando == "reenviar":
        db.actualizar_pedido(pedido_id, estado=db.ESPERANDO_PRECIO)
        pedidos.solicitar_precio(pedido_id)
        return f"Listo, volví a consultar el precio del #{pedido_id} al proveedor."

    if comando == "no":
        db.actualizar_pedido(pedido_id, estado=db.CANCELADO)
        aviso = f"Hola! Le escribimos de {config.NOMBRE_OPTICA} por su pedido #{pedido_id}: lamentablemente no vamos a poder avanzar"
        aviso += f" ({resto})." if resto else "."
        aviso += " Cualquier consulta, escríbanos por acá."
        whatsapp.enviar(pedido["telefono"], aviso)
        pedidos.anotar_en_conversacion(pedido["telefono"], aviso)
        return f"Pedido #{pedido_id} cancelado y cliente avisado."

    if pedido["estado"] in (db.ACEPTADO, db.CANCELADO, db.RECHAZADO_CLIENTE):
        return f"El pedido #{pedido_id} ya está '{pedido['estado']}'."

    if comando == "ok":
        if not pedido["opciones"] or any(o["precio"] is None for o in pedido["opciones"]):
            return f"El #{pedido_id} todavía no tiene todos los precios. Usá *PRECIO {pedido_id} monto*."
        precios = None
    else:  # precio
        try:
            precios = [_monto(x) for x in re.split(r"\s+", resto) if x]
        except ValueError:
            precios = []
        cantidad = max(len(pedido["opciones"]), 1)
        if len(precios) != cantidad:
            return f"Necesito {cantidad} monto(s) para el #{pedido_id}, uno por opción. Ejemplo: *PRECIO {pedido_id} " + \
                   " ".join(["450000"] * cantidad) + "*"

    pedidos.enviar_cotizacion(pedido_id, precios)
    return f"✅ Presupuesto del pedido #{pedido_id} enviado al cliente."
