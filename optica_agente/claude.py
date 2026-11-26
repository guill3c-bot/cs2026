"""Llamadas a la API de Claude, con fallback del lado del servidor y manejo de rechazos."""
import json
import logging

import anthropic

from . import config

log = logging.getLogger(__name__)

# Se crea al primer uso; los tests lo reemplazan por un cliente falso.
cliente = None


class RespuestaRechazada(Exception):
    """Claude (y su modelo de respaldo) declinaron la solicitud."""


def _cliente():
    global cliente
    if cliente is None:
        cliente = anthropic.Anthropic()
    return cliente


def crear_mensaje(*, system: str, messages: list, tools: list | None = None,
                  formato: dict | None = None):
    """Una llamada a la Messages API con la configuración común del proyecto."""
    output_config = {"effort": config.ESFUERZO}
    if formato:
        output_config["format"] = formato
    params = dict(
        model=config.MODELO,
        max_tokens=16000,
        system=system,
        messages=messages,
        thinking={"type": "adaptive"},
        output_config=output_config,
        cache_control={"type": "ephemeral"},
        # Si el modelo declina por políticas, la API reintenta con el respaldo recomendado.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if tools:
        params["tools"] = tools
    try:
        respuesta = _cliente().beta.messages.create(**params)
    except anthropic.RateLimitError:
        log.warning("Límite de uso de la API alcanzado")
        raise
    except anthropic.APIStatusError as e:
        log.error("Error de la API de Claude (%s): %s", e.status_code, e.message)
        raise
    except anthropic.APIConnectionError:
        log.error("No se pudo conectar con la API de Claude")
        raise
    if respuesta.stop_reason == "refusal":
        raise RespuestaRechazada(str(getattr(respuesta, "stop_details", "")))
    return respuesta


def bloques_a_dicts(contenido) -> list[dict]:
    """Serializa los bloques de la respuesta tal cual (incluye thinking) para reenviarlos."""
    return [b.model_dump(mode="json", exclude_none=True) for b in contenido]


def texto_de(respuesta) -> str:
    return "\n".join(b.text for b in respuesta.content if b.type == "text").strip()


def json_de(respuesta) -> dict:
    return json.loads(texto_de(respuesta))
