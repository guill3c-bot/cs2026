"""Simulador por consola: probá el flujo completo sin Twilio (usa la API de Claude real).

    MODO_PRUEBA=1 python simulador.py

Escribí con un prefijo para elegir quién habla:
    c: hola, quiero hacerme unos anteojos   (cliente)
    p: #1 sale 38.000, demora 5 días        (proveedor)
    d: OK 1                                 (dueño)
"""
import os

os.environ.setdefault("MODO_PRUEBA", "1")
os.environ.setdefault("NUMERO_DUENIO", "+5490000000001")
os.environ.setdefault("NUMERO_PROVEEDOR", "+5490000000002")
os.environ.setdefault("RUTA_DB", "simulador.db")

from optica_agente import app, config  # noqa: E402

NUMERO_CLIENTE = "+5490000000099"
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
    app.despachar(QUIEN[linea[0]], linea[2:].strip(), [])
