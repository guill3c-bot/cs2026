"""Comandos que el dueño de la óptica envía por WhatsApp."""
import re

from . import db, pedidos, whatsapp
from . import config

AYUDA = """Comandos:
• *OK 12* — envía al cliente el precio sugerido del pedido 12
• *PRECIO 12 45000* — envía al cliente ese precio
• *NO 12 motivo* — cancela el pedido (le avisa al cliente con el motivo)
• *REENVIAR 12* — vuelve a pedir precio al proveedor
• *PEDIDOS* — lista los pedidos abiertos
• *VER 12* — detalle de un pedido"""


def _monto(texto: str) -> float:
    limpio = texto.replace("$", "").replace(".", "").replace(" ", "").replace(",", ".")
    if limpio.lower().endswith("k"):
        return float(limpio[:-1]) * 1000
    return float(limpio)


def procesar(texto: str) -> None:
    whatsapp.enviar(config.NUMERO_DUENIO, responder(texto))


def responder(texto: str) -> str:
    t = texto.strip()
    m = re.match(r"(?i)^(ok|precio|no|reenviar|ver)\s+#?(\d+)\s*(.*)$", t, re.S)
    if re.match(r"(?i)^pedidos\b", t):
        abiertos = db.pedidos_por_estado(*db.ESTADOS_ABIERTOS)
        if not abiertos:
            return "No hay pedidos abiertos."
        return "\n".join(
            f"#{p['id']} {p['nombre'] or p['telefono']} — {p['estado']}"
            + (f" — {pedidos.formato_precio(p['precio_venta'])}" if p["precio_venta"] else "")
            for p in abiertos
        )
    if not m:
        return AYUDA

    comando, pedido_id, resto = m.group(1).lower(), int(m.group(2)), m.group(3).strip()
    pedido = db.obtener_pedido(pedido_id)
    if not pedido:
        return f"No encontré el pedido #{pedido_id}."

    if comando == "ver":
        extra = f"\nEstado: {pedido['estado']}"
        if pedido["costo"] is not None:
            extra += f"\nCosto: {pedidos.formato_precio(pedido['costo'])}"
        if pedido["precio_venta"] is not None:
            extra += f"\nPrecio: {pedidos.formato_precio(pedido['precio_venta'])}"
        return pedidos.resumen_completo(pedido) + extra

    if comando == "reenviar":
        db.actualizar_pedido(pedido_id, estado=db.ESPERANDO_PRECIO)
        pedidos.solicitar_precio(pedido_id)
        return f"Listo, volví a consultar el precio del #{pedido_id} al proveedor."

    if comando == "no":
        db.actualizar_pedido(pedido_id, estado=db.CANCELADO)
        aviso = f"Hola! Te escribimos de {config.NOMBRE_OPTICA} por tu pedido #{pedido_id}: lamentablemente no vamos a poder avanzar"
        aviso += f" ({resto})." if resto else "."
        aviso += " Cualquier consulta, escribinos por acá."
        whatsapp.enviar(pedido["telefono"], aviso)
        pedidos._anotar_en_conversacion(pedido["telefono"], aviso)
        return f"Pedido #{pedido_id} cancelado y cliente avisado."

    if pedido["estado"] in (db.ACEPTADO, db.CANCELADO, db.RECHAZADO_CLIENTE):
        return f"El pedido #{pedido_id} ya está '{pedido['estado']}'."

    if comando == "ok":
        if pedido["precio_venta"] is None:
            return f"El #{pedido_id} todavía no tiene precio. Usá *PRECIO {pedido_id} monto*."
        precio = pedido["precio_venta"]
    else:  # precio
        try:
            precio = _monto(resto)
        except ValueError:
            return f"No entendí el monto. Ejemplo: *PRECIO {pedido_id} 45000*"

    pedidos.enviar_cotizacion(pedido_id, precio)
    return f"✅ Presupuesto de {pedidos.formato_precio(precio)} enviado al cliente del pedido #{pedido_id}."
