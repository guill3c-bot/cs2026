"""Servidor web que recibe los webhooks de WhatsApp (Twilio) y despacha cada mensaje."""
import logging
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, abort, request, send_file
from werkzeug.middleware.proxy_fix import ProxyFix

from . import agente_cliente, claude, config, db, duenio, proveedor, whatsapp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("optica")

app = Flask(__name__)
# Detrás de ngrok / un proxy HTTPS: necesario para que la validación de firma vea la URL real.
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

_ejecutor = ThreadPoolExecutor(max_workers=8)
_candados: dict[str, threading.Lock] = defaultdict(threading.Lock)  # un lote a la vez por número

# Mensajes que llegan seguidos del mismo número se juntan antes de procesarlos.
_buffer: dict[str, list[dict]] = defaultdict(list)
_temporizadores: dict[str, threading.Timer] = {}
_candado_buffer = threading.Lock()

RESPUESTA_VACIA = ('<?xml version="1.0" encoding="UTF-8"?><Response></Response>', 200,
                   {"Content-Type": "text/xml"})


def recibir(numero: str, texto: str, medios: list[tuple[str, str]]) -> None:
    """Encola un mensaje entrante. `medios` = [(url, content_type), ...]."""
    item = {"texto": texto, "medios": medios}
    if numero == config.NUMERO_DUENIO or config.ESPERA_SEGUNDOS <= 0:
        _ejecutor.submit(procesar_lote, numero, [item])  # tus comandos se procesan de a uno
        return
    with _candado_buffer:
        _buffer[numero].append(item)
        if numero in _temporizadores:
            _temporizadores[numero].cancel()
        t = threading.Timer(config.ESPERA_SEGUNDOS, _vaciar, args=(numero,))
        t.daemon = True
        _temporizadores[numero] = t
        t.start()


def _vaciar(numero: str) -> None:
    with _candado_buffer:
        items = _buffer.pop(numero, [])
        _temporizadores.pop(numero, None)
    if items:
        _ejecutor.submit(procesar_lote, numero, items)


def procesar_lote(numero: str, items: list[dict]) -> None:
    """Descarga adjuntos, transcribe audios y une los mensajes en uno solo."""
    with _candados[numero]:
        partes, adjuntos = [], []
        for item in items:
            for url, tipo in item["medios"]:
                try:
                    adj = whatsapp.descargar_y_guardar(numero, url, tipo)
                except Exception:
                    log.exception("No se pudo descargar un adjunto de %s", numero)
                    partes.append("(envió un archivo que no se pudo descargar)")
                    continue
                if whatsapp.es_audio(adj):
                    transcripcion = whatsapp.transcribir(adj)
                    partes.append(f"🎤 (audio): {transcripcion}" if transcripcion
                                  else "🎤 (envió un audio que no se pudo transcribir)")
                else:
                    adjuntos.append(adj)
            if item["texto"].strip():
                partes.append(item["texto"].strip())
        despachar(numero, "\n".join(partes), adjuntos)


def despachar(numero: str, texto: str, adjuntos: list[dict]) -> None:
    """Decide quién escribió y procesa el mensaje."""
    try:
        if numero == config.NUMERO_DUENIO:
            duenio.procesar(texto)
        elif numero == config.NUMERO_PROVEEDOR:
            proveedor.procesar(texto, adjuntos)
        elif db.esta_pausado(numero):
            from . import pedidos
            whatsapp.enviar(config.NUMERO_DUENIO, f"💬 {numero} (pausado) escribió:\n{texto}\n\nRespondé con *DECIR {numero} texto*", adjuntos)
            pedidos.anotar_en_conversacion(numero, texto, autor="el propio cliente, mientras lo atendía una persona")
        else:
            respuesta = agente_cliente.atender(numero, texto, adjuntos)
            whatsapp.enviar(numero, respuesta)
    except claude.RespuestaRechazada:
        log.warning("Solicitud rechazada por el modelo (%s)", numero)
        whatsapp.enviar(config.NUMERO_DUENIO, f"⚠️ No pude procesar un mensaje de {numero}. Respondele vos:\n{texto}", adjuntos)
    except Exception:
        log.exception("Error procesando mensaje de %s", numero)
        whatsapp.enviar(config.NUMERO_DUENIO, f"⚠️ Error procesando un mensaje de {numero}. Revisá los logs.\n{texto}")
        if numero not in (config.NUMERO_DUENIO, config.NUMERO_PROVEEDOR):
            whatsapp.enviar(numero, "Disculpe, tuve un problema técnico. En breve alguien de la óptica le responde.")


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
    medios = [(request.form[f"MediaUrl{i}"], request.form.get(f"MediaContentType{i}", ""))
              for i in range(int(request.form.get("NumMedia", "0") or 0))]
    # Respondemos ya a Twilio (tiene timeout de 15 s) y procesamos en segundo plano.
    recibir(numero, request.form.get("Body", ""), medios)
    return RESPUESTA_VACIA


@app.get("/adjunto/<token>")
def adjunto(token: str):
    """Sirve fotos para que Twilio las reenvíe (el token es secreto y no adivinable)."""
    adj = db.adjunto_por_token(token)
    if not adj:
        abort(404)
    return send_file(adj["ruta"], mimetype=adj["tipo"])


@app.get("/salud")
def salud():
    return {"ok": True}


db.inicializar()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
