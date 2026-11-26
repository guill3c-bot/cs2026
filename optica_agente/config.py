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
NOMBRE_OPTICA = os.environ.get("NOMBRE_OPTICA", "la óptica")
MARGEN_PORCENTAJE = float(os.environ.get("MARGEN_PORCENTAJE", "60"))
REDONDEO = int(os.environ.get("REDONDEO", "100"))  # redondea el precio sugerido hacia arriba
MONEDA = os.environ.get("MONEDA", "$")
HORARIO = os.environ.get("HORARIO", "lunes a viernes de 9 a 19 hs, sábados de 9 a 13 hs")
DIAS_CONVERSACION = int(os.environ.get("DIAS_CONVERSACION", "7"))  # tras N días sin hablar, se arranca de cero

# --- Claude ---
MODELO = os.environ.get("CLAUDE_MODELO", "claude-opus-5-5")
ESFUERZO = os.environ.get("CLAUDE_ESFUERZO", "medium")

# --- Base de datos ---
RUTA_DB = os.environ.get("RUTA_DB", "optica.db")
