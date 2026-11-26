"""Lógica de negocio de los pedidos: textos, precios y avisos."""
import math

from . import config, db, whatsapp


def _grad(valor) -> str:
    if valor is None:
        return "-"
    return f"{valor:+.2f}" if isinstance(valor, (int, float)) else str(valor)


def _ojo(nombre: str, ojo: dict | None) -> str:
    ojo = ojo or {}
    linea = f"{nombre}: Esf {_grad(ojo.get('esfera'))}  Cil {_grad(ojo.get('cilindro'))}"
    if ojo.get("eje") is not None:
        linea += f"  Eje {ojo['eje']}°"
    if ojo.get("adicion") is not None:
        linea += f"  Add {_grad(ojo['adicion'])}"
    return linea


def resumen_tecnico(datos: dict) -> str:
    """Lo que necesita el laboratorio para cotizar (sin datos personales del cliente)."""
    receta = datos.get("receta") or {}
    lente = datos.get("lente") or {}
    armazon = datos.get("armazon") or {}
    lineas = [_ojo("OD", receta.get("od")), _ojo("OI", receta.get("oi"))]
    if receta.get("dip"):
        lineas.append(f"DIP: {receta['dip']} mm")
    detalle = ", ".join(x for x in [lente.get("tipo"), lente.get("material"), *(lente.get("tratamientos") or [])] if x)
    lineas.append(f"Lente: {detalle or 'a definir'}")
    if lente.get("color_o_filtro"):
        lineas.append(f"Color/filtro: {lente['color_o_filtro']}")
    if armazon.get("trae_propio"):
        lineas.append("Armazón: lo trae el cliente" + (f" ({armazon['descripcion']})" if armazon.get("descripcion") else ""))
    elif armazon.get("descripcion"):
        lineas.append(f"Armazón: {armazon['descripcion']}")
    return "\n".join(lineas)


def resumen_completo(pedido: dict) -> str:
    d = pedido["datos"]
    cliente = d.get("cliente") or {}
    lineas = [
        f"Pedido #{pedido['id']} — {cliente.get('nombre') or pedido.get('nombre') or 'sin nombre'} ({pedido['telefono']})",
        resumen_tecnico(d),
    ]
    if cliente.get("obra_social"):
        lineas.append(f"Obra social: {cliente['obra_social']}")
    if cliente.get("fecha_deseada"):
        lineas.append(f"Para: {cliente['fecha_deseada']}")
    if d.get("notas"):
        lineas.append(f"Notas: {d['notas']}")
    return "\n".join(lineas)


def precio_sugerido(costo: float) -> float:
    bruto = costo * (1 + config.MARGEN_PORCENTAJE / 100)
    return math.ceil(bruto / config.REDONDEO) * config.REDONDEO


def formato_precio(valor: float) -> str:
    return f"{config.MONEDA}{valor:,.0f}".replace(",", ".")


# ---------- Pasos del flujo ----------

def solicitar_precio(pedido_id: int) -> None:
    pedido = db.obtener_pedido(pedido_id)
    texto = (
        f"Hola! Te consulto precio desde {config.NOMBRE_OPTICA}.\n"
        f"*Pedido #{pedido_id}*\n"
        f"{resumen_tecnico(pedido['datos'])}\n\n"
        f"¿Precio y demora? Por favor respondé indicando el #{pedido_id}. Gracias!"
    )
    whatsapp.enviar(config.NUMERO_PROVEEDOR, texto)


def precio_recibido(pedido_id: int, costo: float | None, demora: str | None, nota: str | None) -> None:
    """Guarda la respuesta del proveedor y te pide aprobación."""
    sugerido = precio_sugerido(costo) if costo is not None else None
    db.actualizar_pedido(pedido_id, estado=db.PRECIO_RECIBIDO, costo=costo,
                         precio_venta=sugerido, demora=demora, nota_proveedor=nota)
    pedido = db.obtener_pedido(pedido_id)
    lineas = ["🧾 *El proveedor respondió*", resumen_completo(pedido), ""]
    if costo is not None:
        lineas.append(f"Costo: {formato_precio(costo)}  →  Sugerido (+{config.MARGEN_PORCENTAJE:g}%): *{formato_precio(sugerido)}*")
    else:
        lineas.append("⚠️ No pude identificar un precio en la respuesta.")
    if demora:
        lineas.append(f"Demora: {demora}")
    if nota:
        lineas.append(f"Nota del proveedor: {nota}")
    lineas += [
        "",
        f"Respondé:\n• *OK {pedido_id}* para enviar el sugerido al cliente\n"
        f"• *PRECIO {pedido_id} 45000* para enviar otro precio\n"
        f"• *NO {pedido_id} motivo* para cancelar",
    ]
    whatsapp.enviar(config.NUMERO_DUENIO, "\n".join(lineas))


def enviar_cotizacion(pedido_id: int, precio: float) -> None:
    pedido = db.obtener_pedido(pedido_id)
    db.actualizar_pedido(pedido_id, estado=db.COTIZADO, precio_venta=precio)
    nombre = (pedido["datos"].get("cliente") or {}).get("nombre") or pedido.get("nombre") or ""
    texto = (
        f"Hola{(' ' + nombre.split()[0]) if nombre else ''}! Ya tenemos el presupuesto de tu pedido #{pedido_id}:\n\n"
        f"{resumen_tecnico(pedido['datos'])}\n\n"
        f"*Total: {formato_precio(precio)}*"
    )
    if pedido.get("demora"):
        texto += f"\nDemora estimada: {pedido['demora']}"
    texto += "\n\n¿Querés que lo encarguemos? Respondé *sí* para confirmar o contanos si tenés alguna duda."
    whatsapp.enviar(pedido["telefono"], texto)
    # Que el agente sepa en la próxima charla que se envió este presupuesto.
    _anotar_en_conversacion(pedido["telefono"], texto)


def _anotar_en_conversacion(telefono: str, texto: str) -> None:
    """Agrega al historial del cliente un mensaje enviado fuera de la charla con el agente.

    Sólo se agrega al final (nunca se edita lo anterior). Si el historial termina en un
    turno del asistente, se suma como nota del sistema dentro del próximo turno del cliente.
    """
    mensajes = db.cargar_conversacion(telefono)
    nota = f"[Mensaje enviado automáticamente al cliente por la óptica]\n{texto}"
    pendientes = [m for m in mensajes[-1:] if m.get("_nota_pendiente")]
    if pendientes:
        pendientes[0]["texto"] += "\n\n" + nota
    else:
        mensajes.append({"_nota_pendiente": True, "texto": nota})
    db.guardar_conversacion(telefono, mensajes)
