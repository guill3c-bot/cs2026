# Secretaria virtual para óptica (WhatsApp + Claude)

Un agente que atiende a los clientes por WhatsApp, toma los pedidos, le pide precio al proveedor y te pasa la respuesta para que la apruebes.

## Cómo funciona

```
Cliente ──WhatsApp──▶ Agente (Claude)
                        │ junta receta, tipo de lente, armazón y datos
                        │ (lee fotos de recetas y pide confirmar)
                        ▼
                 registra Pedido #N ──▶ Proveedor: "Pedido #N … ¿precio y demora?"
                                              │
Proveedor responde "el 12 sale 38 mil, 5 días"│
                        ▼                     ▼
          Claude extrae precio/demora y lo asigna al pedido
                        ▼
Vos (dueño) ◀── "Costo $38.000 → sugerido $60.800. Respondé OK 12 / PRECIO 12 … / NO 12"
                        │ OK 12
                        ▼
Cliente ◀── presupuesto ── "sí" ──▶ el agente lo registra y te avisa ✅
```

El sistema reconoce quién escribe por el número:

| Quién | Qué pasa con sus mensajes |
|---|---|
| `NUMERO_DUENIO` (vos) | Se interpretan como comandos (ver abajo) |
| `NUMERO_PROVEEDOR` | Claude extrae precios y los asigna a los pedidos que esperan precio |
| Cualquier otro número | Lo atiende la secretaria virtual |

Al proveedor se le mandan solo los datos técnicos (graduación, lente, armazón), nunca los datos personales del cliente.

### Comandos del dueño

| Comando | Acción |
|---|---|
| `OK 12` | Envía al cliente el precio sugerido (costo + `MARGEN_PORCENTAJE`, redondeado) |
| `PRECIO 12 45000` | Envía al cliente el precio que indiques |
| `NO 12 motivo` | Cancela el pedido y le avisa al cliente |
| `REENVIAR 12` | Vuelve a pedir el precio al proveedor |
| `PEDIDOS` | Lista los pedidos abiertos |
| `VER 12` | Muestra el detalle de un pedido |

Además te llegan avisos de cada pedido nuevo, de lo que acepta o rechaza el cliente, de los mensajes del proveedor que no se pudieron asignar a un pedido y de los clientes que piden hablar con una persona.

## Instalación

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # completá los valores
```

### 1. Probalo sin WhatsApp (simulador)

Necesitás solo la API key de Claude (`ANTHROPIC_API_KEY`, se saca en console.anthropic.com):

```bash
export ANTHROPIC_API_KEY=...
python simulador.py
> c: hola, quiero hacerme anteojos nuevos
> p: el #1 sale 38.000, demora 5 días hábiles
> d: OK 1
> c: sí, dale
```

### 2. Conectalo a WhatsApp (Twilio)

1. Creá una cuenta en Twilio y activá **WhatsApp** (para probar alcanza el *Sandbox*; para producción, registrá el número de la óptica como WhatsApp Business sender).
2. Completá `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` y `TWILIO_WHATSAPP_FROM` en `.env`.
3. Levantá el servidor y exponelo a internet (por ejemplo, con ngrok):
   ```bash
   set -a; source .env; set +a
   gunicorn -w 1 --threads 8 -b 0.0.0.0:8000 optica_agente.app:app
   ngrok http 8000
   ```
4. En Twilio, en la configuración del número/sandbox, poné como webhook de mensajes entrantes `https://TU-URL/webhook` (método POST).

> Usá **un solo worker** (`-w 1`), porque el orden de los mensajes de cada número se controla dentro del proceso.

### Importante: la ventana de 24 h de WhatsApp

WhatsApp solo deja mandar mensajes libres a quien te escribió en las últimas 24 h. Esto afecta dos casos:
- **El proveedor:** si hace más de 24 h que no te escribe, la consulta de precio no le llega. Lo más fácil es pedirle que te mande un mensaje cada mañana. Si no, creá en Twilio una *plantilla aprobada* para la consulta de precio y usala en `pedidos.solicitar_precio`.
- **El cliente:** si el presupuesto tarda más de 24 h, hace falta una plantilla del tipo "Ya tenemos tu presupuesto, respondé para verlo".

Con vos (el dueño) pasa lo mismo: escribile al número de la óptica al menos una vez por día, por ejemplo con `PEDIDOS`.

## Configuración

Las variables están en `.env.example`. Las principales:

- `MARGEN_PORCENTAJE`: margen que se suma al costo para calcular el precio sugerido (por defecto 60 %).
- `REDONDEO`: el precio sugerido se redondea hacia arriba a este múltiplo (por defecto 100).
- `NOMBRE_OPTICA`, `HORARIO`: los usa la secretaria al hablar con los clientes.
- `CLAUDE_ESFUERZO`: `low`, `medium` o `high`. Con más esfuerzo responde con más cuidado, pero tarda más y cuesta más.

Para cambiar cómo habla la secretaria o qué datos pide, editá `SISTEMA` en `optica_agente/agente_cliente.py`.

## Detalles técnicos

- Usa el modelo `claude-opus-5-5` con razonamiento adaptativo. Tiene activado el *fallback* del lado del servidor (`fallbacks: "default"`): si el modelo rechaza un pedido por políticas de uso, la API lo reintenta con un modelo de respaldo. Si igual se rechaza, te llega un aviso.
- Los datos del pedido se registran con una herramienta de esquema estricto, y la respuesta del proveedor se interpreta con *structured outputs* (JSON validado).
- Todo se guarda en SQLite (`optica.db`): los pedidos, el historial de cada cliente (se reinicia después de `DIAS_CONVERSACION` días sin hablar) y los mensajes del proveedor.
- El webhook le responde a Twilio enseguida y procesa el mensaje en segundo plano.
- Las pruebas usan un Claude falso, así que no consumen la API: `pytest -q`.

## Estructura

```
optica_agente/
  app.py            webhook de Twilio y ruteo por número
  agente_cliente.py la secretaria: prompt, herramientas y bucle con Claude
  proveedor.py      interpreta las respuestas del proveedor
  duenio.py         comandos del dueño
  pedidos.py        textos, precio sugerido y pasos del flujo
  db.py             SQLite
  whatsapp.py       envío y adjuntos (Twilio)
  claude.py         llamadas a la API de Claude
simulador.py        prueba por consola sin WhatsApp
tests/              prueba del flujo completo
```
