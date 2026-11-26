"""Configuración leída de variables de entorno (ver .env.example)."""
import os


def _numero(var: str, defecto: str = "") -> str:
    """Normaliza un número a formato E.164 sin el prefijo 'whatsapp:'."""
    valor = os.environ.get(var, defecto).strip()
    return valor.removeprefix("whatsapp:")


# --- Números de WhatsApp ---
NUMERO_DUENIO = _numero("NUMERO_DUENIO")          # vos: aprobás precios
NUMERO_PROVEEDOR = _numero("NUMERO_PROVEEDOR")    # laboratorio / proveedor
TWILIO_WHATSAPP_FROM = _numero("TWILIO_WHATSAPP_FROM")  # número de la óptica en Twilio

# --- Twilio ---
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
VALIDAR_FIRMA_TWILIO = os.environ.get("VALIDAR_FIRMA_TWILIO", "1") == "1"

# Si es "1", los mensajes salientes se imprimen en consola en lugar de enviarse.
MODO_PRUEBA = os.environ.get("MODO_PRUEBA", "0") == "1"

# --- Negocio ---
NOMBRE_OPTICA = os.environ.get("NOMBRE_OPTICA", "Óptica Asunción")
MARGEN_PORCENTAJE = float(os.environ.get("MARGEN_PORCENTAJE", "60"))
REDONDEO = int(os.environ.get("REDONDEO", "5000"))  # redondea el precio sugerido hacia arriba
MONEDA = os.environ.get("MONEDA", "Gs.").strip()
SENA_PORCENTAJE = float(os.environ.get("SENA_PORCENTAJE", "50"))
# Texto libre con dirección, horario, formas de pago, cómo trabajan, preguntas frecuentes...
RUTA_INFO_NEGOCIO = os.environ.get("RUTA_INFO_NEGOCIO", "negocio.txt")
# Segundos que se espera a que el cliente termine de escribir antes de responder
# (la gente manda varios mensajes cortos seguidos).
ESPERA_SEGUNDOS = float(os.environ.get("ESPERA_SEGUNDOS", "10"))
DIAS_CONVERSACION = int(os.environ.get("DIAS_CONVERSACION", "7"))  # tras N días sin hablar, se arranca de cero

# URL pública del servidor (ej. la de ngrok). Hace falta para reenviar fotos al proveedor
# y a vos; si está vacía, se manda solo texto.
URL_PUBLICA = os.environ.get("URL_PUBLICA", "").rstrip("/")
RUTA_ADJUNTOS = os.environ.get("RUTA_ADJUNTOS", "adjuntos")

# --- Transcripción de audios (API compatible con OpenAI /audio/transcriptions) ---
# Claude no escucha audio, así que los audios se transcriben con otro servicio.
TRANSCRIPCION_URL = os.environ.get("TRANSCRIPCION_URL", "https://api.openai.com/v1/audio/transcriptions")
TRANSCRIPCION_MODELO = os.environ.get("TRANSCRIPCION_MODELO", "whisper-1")
TRANSCRIPCION_API_KEY = os.environ.get("TRANSCRIPCION_API_KEY", "")

# --- Claude ---
MODELO = os.environ.get("CLAUDE_MODELO", "claude-opus-5-5")
ESFUERZO = os.environ.get("CLAUDE_ESFUERZO", "medium")



def info_negocio() -> str:
    try:
        with open(RUTA_INFO_NEGOCIO, encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""


# --- Base de datos ---
RUTA_DB = os.environ.get("RUTA_DB", "optica.db")
