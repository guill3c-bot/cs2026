"""Envío de mensajes y descarga de adjuntos de WhatsApp vía Twilio."""
import base64
import logging

import requests

from . import config

log = logging.getLogger(__name__)

LIMITE_CARACTERES = 1500  # Twilio corta en 1600

# En modo prueba los mensajes quedan acá (útil para tests y el simulador).
enviados: list[tuple[str, str]] = []

_cliente_twilio = None


def _twilio():
    global _cliente_twilio
    if _cliente_twilio is None:
        from twilio.rest import Client

        _cliente_twilio = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN)
    return _cliente_twilio


def _partir(texto: str) -> list[str]:
    partes, actual = [], ""
    for parrafo in texto.split("\n"):
        if len(actual) + len(parrafo) + 1 > LIMITE_CARACTERES and actual:
            partes.append(actual)
            actual = ""
        actual = f"{actual}\n{parrafo}" if actual else parrafo
    if actual:
        partes.append(actual)
    return partes


def enviar(numero: str, texto: str) -> None:
    """Envía `texto` al número (formato +54911...)."""
    texto = texto.strip()
    if not texto:
        return
    if config.MODO_PRUEBA:
        enviados.append((numero, texto))
        print(f"\n📤 → {numero}:\n{texto}\n")
        return
    for parte in _partir(texto):
        _twilio().messages.create(
            from_=f"whatsapp:{config.TWILIO_WHATSAPP_FROM}",
            to=f"whatsapp:{numero}",
            body=parte,
        )
    log.info("Mensaje enviado a %s (%d caracteres)", numero, len(texto))


def descargar_adjunto(url: str) -> tuple[bytes, str]:
    """Descarga un adjunto de Twilio (requiere autenticación)."""
    resp = requests.get(url, auth=(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN), timeout=30)
    resp.raise_for_status()
    return resp.content, resp.headers.get("Content-Type", "application/octet-stream")


TIPOS_IMAGEN = {"image/jpeg", "image/png", "image/gif", "image/webp"}


def adjunto_a_bloque(contenido: bytes, tipo: str) -> dict | None:
    """Convierte un adjunto en un bloque de contenido para Claude (imagen o PDF)."""
    tipo = tipo.split(";")[0].strip().lower()
    datos = base64.standard_b64encode(contenido).decode()
    if tipo in TIPOS_IMAGEN:
        return {"type": "image", "source": {"type": "base64", "media_type": tipo, "data": datos}}
    if tipo == "application/pdf":
        return {"type": "document", "source": {"type": "base64", "media_type": tipo, "data": datos}}
    return None
