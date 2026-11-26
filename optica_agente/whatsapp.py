"""Envío de mensajes, adjuntos y transcripción de audios de WhatsApp (vía Twilio)."""
import base64
import logging
import mimetypes
import os
import secrets

import requests

from . import config, db

log = logging.getLogger(__name__)

LIMITE_CARACTERES = 1500  # Twilio corta en 1600

# En modo prueba los mensajes quedan acá (útil para tests y el simulador).
enviados: list[tuple[str, str]] = []
fotos_enviadas: list[tuple[str, list[str]]] = []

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


def enviar(numero: str, texto: str, adjuntos: list[dict] | None = None) -> None:
    """Envía `texto` al número (formato +595...). `adjuntos` son filas de la tabla adjuntos."""
    texto = texto.strip()
    urls = [url_publica(a) for a in adjuntos or []]
    urls = [u for u in urls if u]
    if not texto and not urls:
        return
    if config.MODO_PRUEBA:
        enviados.append((numero, texto))
        if urls:
            fotos_enviadas.append((numero, urls))
        print(f"\n📤 → {numero}:\n{texto}" + (f"\n📎 {', '.join(urls)}" if urls else "") + "\n")
        return
    for url in urls:  # Twilio manda una foto por mensaje
        _twilio().messages.create(from_=f"whatsapp:{config.TWILIO_WHATSAPP_FROM}", to=f"whatsapp:{numero}", media_url=[url])
    for parte in _partir(texto):
        _twilio().messages.create(from_=f"whatsapp:{config.TWILIO_WHATSAPP_FROM}", to=f"whatsapp:{numero}", body=parte)
    log.info("Mensaje enviado a %s (%d caracteres, %d fotos)", numero, len(texto), len(urls))


# ---------- Adjuntos entrantes ----------

TIPOS_IMAGEN = {"image/jpeg", "image/png", "image/gif", "image/webp"}


def _tipo_base(tipo: str) -> str:
    return tipo.split(";")[0].strip().lower()


def descargar_y_guardar(telefono: str, url: str, tipo: str) -> dict:
    """Descarga un adjunto de Twilio, lo guarda en disco y lo registra en la base."""
    resp = requests.get(url, auth=(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN), timeout=60)
    resp.raise_for_status()
    return guardar(telefono, resp.content, tipo or resp.headers.get("Content-Type", ""))


def guardar(telefono: str, contenido: bytes, tipo: str) -> dict:
    tipo = _tipo_base(tipo) or "application/octet-stream"
    token = secrets.token_urlsafe(24)
    extension = mimetypes.guess_extension(tipo) or ".bin"
    os.makedirs(config.RUTA_ADJUNTOS, exist_ok=True)
    ruta = os.path.abspath(os.path.join(config.RUTA_ADJUNTOS, token + extension))
    with open(ruta, "wb") as f:
        f.write(contenido)
    adjunto_id = db.guardar_adjunto(telefono, tipo, ruta, token)
    return db.obtener_adjunto(adjunto_id)


def url_publica(adjunto: dict) -> str | None:
    if not config.URL_PUBLICA or not adjunto["tipo"] in TIPOS_IMAGEN | {"application/pdf"}:
        return None
    return f"{config.URL_PUBLICA}/adjunto/{adjunto['token']}"


def es_audio(adjunto: dict) -> bool:
    return adjunto["tipo"].startswith("audio/")


def bloque_para_claude(adjunto: dict) -> dict | None:
    """Convierte un adjunto en un bloque de contenido para Claude (imagen o PDF)."""
    if adjunto["tipo"] not in TIPOS_IMAGEN | {"application/pdf"}:
        return None
    with open(adjunto["ruta"], "rb") as f:
        datos = base64.standard_b64encode(f.read()).decode()
    clase = "image" if adjunto["tipo"] in TIPOS_IMAGEN else "document"
    return {"type": clase, "source": {"type": "base64", "media_type": adjunto["tipo"], "data": datos}}


def transcribir(adjunto: dict) -> str | None:
    """Transcribe un audio. Devuelve None si no hay servicio configurado o falla."""
    if not config.TRANSCRIPCION_API_KEY:
        return None
    try:
        with open(adjunto["ruta"], "rb") as f:
            resp = requests.post(
                config.TRANSCRIPCION_URL,
                headers={"Authorization": f"Bearer {config.TRANSCRIPCION_API_KEY}"},
                data={"model": config.TRANSCRIPCION_MODELO, "language": "es"},
                files={"file": (os.path.basename(adjunto["ruta"]), f, adjunto["tipo"])},
                timeout=120,
            )
        resp.raise_for_status()
        return resp.json().get("text", "").strip() or None
    except Exception:
        log.exception("No se pudo transcribir el audio %s", adjunto["id"])
        return None
