"""Simulador por consola: probá el flujo completo sin Twilio (usa la API de Claude real).

    MODO_PRUEBA=1 python simulador.py

Escribí con un prefijo para elegir quién habla:
    c: buen día, quería pasar una receta    (cliente)
    c: aquí está | foto=receta.jpg          (cliente con foto; también PDF)
    p: el #1 blue cut 360 mil, AR 300 mil   (proveedor)
    d: OK 1                                 (dueño)
"""
import mimetypes
import os

os.environ.setdefault("MODO_PRUEBA", "1")
os.environ.setdefault("NUMERO_DUENIO", "+595981000001")
os.environ.setdefault("NUMERO_PROVEEDOR", "+595981000002")
os.environ.setdefault("RUTA_DB", "simulador.db")

from optica_agente import app, config, whatsapp  # noqa: E402

NUMERO_CLIENTE = "+595983000099"
QUIEN = {"c": NUMERO_CLIENTE, "p": config.NUMERO_PROVEEDOR, "d": config.NUMERO_DUENIO}

print(__doc__)
print(f"Dueño={config.NUMERO_DUENIO}  Proveedor={config.NUMERO_PROVEEDOR}  Cliente={NUMERO_CLIENTE}\n")
while True:
    try:
        linea = input("> ").strip()
    except (EOFError, KeyboardInterrupt):
        break
    if len(linea) < 2 or linea[1] != ":" or linea[0] not in QUIEN:
        print("Usá c:, p: o d: al principio.")
        continue
    numero, texto, adjuntos = QUIEN[linea[0]], linea[2:].strip(), []
    if "| foto=" in texto:
        texto, ruta = (x.strip() for x in texto.split("| foto=", 1))
        with open(ruta, "rb") as f:
            adjuntos.append(whatsapp.guardar(numero, f.read(), mimetypes.guess_type(ruta)[0] or "image/jpeg"))
    app.despachar(numero, texto, adjuntos)
