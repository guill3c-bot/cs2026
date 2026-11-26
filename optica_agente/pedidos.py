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
        lineas.append("Armazón: propio del cliente" + (f" ({armazon['descripcion']})" if armazon.get("descripcion") else ""))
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
        lineas.append(f"Seguro/obra social: {cliente['obra_social']}")
    if cliente.get("fecha_deseada"):
        lineas.append(f"Para: {cliente['fecha_deseada']}")
    if d.get("notas"):
        lineas.append(f"Notas: {d['notas']}")
    return "\n".join(lineas)


def precio_sugerido(costo: float) -> float:
    bruto = costo * (1 + config.MARGEN_PORCENTAJE / 100)
    return math.ceil(bruto / config.REDONDEO) * config.REDONDEO


def formato_precio(valor: float | None) -> str:
    if valor is None:
        return "s/precio"
    return f"{config.MONEDA} {valor:,.0f}".replace(",", ".")


def sena(precio: float) -> float:
    return math.ceil(precio * config.SENA_PORCENTAJE / 100 / 1000) * 1000


# ---------- Pasos del flujo ----------

def solicitar_precio(pedido_id: int) -> None:
    pedido = db.obtener_pedido(pedido_id)
    texto = (
        f"Buenas! Te consulto precio desde {config.NOMBRE_OPTICA}.\n"
        f"*Pedido #{pedido_id}*\n"
        f"{resumen_tecnico(pedido['datos'])}\n\n"
        f"¿Precio y demora? Si hay opciones (blue cut, antirreflejo, etc.) pasame cada una. "
        f"Por favor indicá el #{pedido_id} en la respuesta. Gracias!"
    )
    recetas = [a for a in pedido["datos"].get("_adjuntos", []) if a.get("es_receta")]
    whatsapp.enviar(config.NUMERO_PROVEEDOR, texto, [db.obtener_adjunto(a["id"]) for a in recetas])


def precio_recibido(pedido_id: int, opciones: list[dict], demora: str | None, nota: str | None) -> None:
    """Guarda la respuesta del proveedor (una o varias opciones) y te pide aprobación."""
    opciones = [
        {"descripcion": o["descripcion"], "costo": o["costo"],
         "precio": precio_sugerido(o["costo"]) if o["costo"] is not None else None}
        for o in opciones
    ]
    db.actualizar_pedido(pedido_id, estado=db.PRECIO_RECIBIDO, opciones=opciones, demora=demora, nota_proveedor=nota)
    pedido = db.obtener_pedido(pedido_id)
    lineas = ["🧾 *El proveedor respondió*", resumen_completo(pedido), ""]
    if opciones:
        lineas.append(f"Costo → sugerido (+{config.MARGEN_PORCENTAJE:g}%):")
        for i, o in enumerate(opciones, 1):
            lineas.append(f"{i}) {o['descripcion']}: {formato_precio(o['costo'])} → *{formato_precio(o['precio'])}*")
    else:
        lineas.append("⚠️ No pude identificar precios en la respuesta.")
    if demora:
        lineas.append(f"Demora: {demora}")
    if nota:
        lineas.append(f"Nota del proveedor: {nota}")
    montos = " ".join(str(int(o["precio"] or 0)) for o in opciones) or "450000"
    lineas += [
        "",
        f"Respondé:\n• *OK {pedido_id}* para enviar los sugeridos al cliente\n"
        f"• *PRECIO {pedido_id} {montos}* para enviar otros precios (uno por opción, en orden)\n"
        f"• *NO {pedido_id} motivo* para cancelar",
    ]
    whatsapp.enviar(config.NUMERO_DUENIO, "\n".join(lineas))


def enviar_cotizacion(pedido_id: int, precios: list[float] | None = None) -> None:
    """Envía el presupuesto al cliente. `precios` reemplaza los sugeridos, en orden."""
    pedido = db.obtener_pedido(pedido_id)
    opciones = pedido["opciones"] or [{"descripcion": "Lentes según su receta", "costo": None, "precio": None}]
    if precios:
        if len(opciones) == 1 and len(precios) == 1:
            opciones[0]["precio"] = precios[0]
        else:
            for o, p in zip(opciones, precios):
                o["precio"] = p
    db.actualizar_pedido(pedido_id, estado=db.COTIZADO, opciones=opciones,
                         precio_venta=opciones[0]["precio"] if len(opciones) == 1 else None)

    nombre = (pedido["datos"].get("cliente") or {}).get("nombre") or pedido.get("nombre") or ""
    lineas = [f"Hola{(' ' + nombre.split()[0]) if nombre else ''}! Le compartimos el presupuesto de sus lentes (pedido #{pedido_id}):", ""]
    if len(opciones) == 1:
        lineas.append(f"🔹 {opciones[0]['descripcion']}: *{formato_precio(opciones[0]['precio'])}*")
    else:
        for i, o in enumerate(opciones, 1):
            lineas.append(f"🔹 Opción {i} — {o['descripcion']}: *{formato_precio(o['precio'])}*")
    if pedido.get("demora"):
        lineas.append(f"\nDemora estimada: {pedido['demora']}")
    lineas.append(f"\nCon una seña del {config.SENA_PORCENTAJE:g}% ya mandamos a preparar el cristal.")
    lineas.append("¿Cuál le gustaría encargar?" if len(opciones) > 1 else "¿Lo encargamos?")
    texto = "\n".join(lineas)
    whatsapp.enviar(pedido["telefono"], texto)
    # Que el agente sepa en la próxima charla que se envió este presupuesto.
    anotar_en_conversacion(pedido["telefono"], texto)


def anotar_en_conversacion(telefono: str, texto: str, autor: str = "la óptica (mensaje automático)") -> None:
    """Agrega al historial del cliente un mensaje que se le envió por fuera del agente.

    Nunca se edita lo anterior: queda como nota pendiente que se suma al próximo
    turno del cliente.
    """
    mensajes = db.cargar_conversacion(telefono)
    nota = f"[Mensaje enviado al cliente por {autor}]\n{texto}"
    if mensajes and mensajes[-1].get("_nota_pendiente"):
        mensajes[-1]["texto"] += "\n\n" + nota
    else:
        mensajes.append({"_nota_pendiente": True, "texto": nota})
    db.guardar_conversacion(telefono, mensajes)
