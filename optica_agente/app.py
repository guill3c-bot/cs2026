"""Servidor web que recibe los webhooks de WhatsApp (Twilio) y despacha cada mensaje."""
import logging
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, abort, request
from werkzeug.middleware.proxy_fix import ProxyFix

from . import agente_cliente, claude, config, db, duenio, proveedor, whatsapp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("optica")

app = Flask(__name__)
# Detrás de ngrok / un proxy HTTPS: necesario para que la validación de firma vea la URL real.
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
_ejecutor = ThreadPoolExecutor(max_workers=8)
_candados: dict[str, threading.Lock] = defaultdict(threading.Lock)  # un mensaje a la vez por número

RESPUESTA_VACIA = ('<?xml version="1.0" encoding="UTF-8"?><Response></Response>', 200,
                   {"Content-Type": "text/xml"})


def despachar(numero: str, texto: str, adjuntos: list[dict]) -> None:
    """Decide quién escribió y procesa el mensaje. Corre en segundo plano."""
    with _candados[numero]:
        try:
            if numero == config.NUMERO_DUENIO:
                duenio.procesar(texto)
            elif numero == config.NUMERO_PROVEEDOR:
                proveedor.procesar(texto)
            else:
                respuesta = agente_cliente.atender(numero, texto, adjuntos)
                whatsapp.enviar(numero, respuesta)
        except claude.RespuestaRechazada:
            log.warning("Solicitud rechazada por el modelo (%s)", numero)
            whatsapp.enviar(config.NUMERO_DUENIO, f"⚠️ No pude procesar un mensaje de {numero}:\n{texto}")
        except Exception:
            log.exception("Error procesando mensaje de %s", numero)
            whatsapp.enviar(config.NUMERO_DUENIO, f"⚠️ Error procesando un mensaje de {numero}. Revisá los logs.\n{texto}")
            if numero not in (config.NUMERO_DUENIO, config.NUMERO_PROVEEDOR):
                whatsapp.enviar(numero, "Disculpá, tuve un problema técnico. En breve alguien de la óptica te responde.")


def _validar_firma() -> None:
    if not config.VALIDAR_FIRMA_TWILIO:
        return
    from twilio.request_validator import RequestValidator

    firma = request.headers.get("X-Twilio-Signature", "")
    if not RequestValidator(config.TWILIO_AUTH_TOKEN).validate(request.url, request.form, firma):
        abort(403)


@app.post("/webhook")
def webhook():
    _validar_firma()
    numero = request.form.get("From", "").removeprefix("whatsapp:")
    texto = request.form.get("Body", "")
    adjuntos = []
    for i in range(int(request.form.get("NumMedia", "0") or 0)):
        try:
            contenido, tipo = whatsapp.descargar_adjunto(request.form[f"MediaUrl{i}"])
            bloque = whatsapp.adjunto_a_bloque(contenido, request.form.get(f"MediaContentType{i}", tipo))
            if bloque:
                adjuntos.append(bloque)
        except Exception:
            log.exception("No se pudo descargar el adjunto %d", i)
    # Respondemos ya a Twilio (tiene timeout de 15 s) y procesamos en segundo plano.
    _ejecutor.submit(despachar, numero, texto, adjuntos)
    return RESPUESTA_VACIA


@app.get("/salud")
def salud():
    return {"ok": True}


db.inicializar()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
