# Secretaria virtual para óptica (WhatsApp + Claude)

Un agente que atiende a los clientes por WhatsApp, toma los pedidos, le pide precio al proveedor y te pasa la respuesta para que la apruebes antes de enviarle el presupuesto al cliente.

## Una conversación típica

```
Cliente:  Buen día / Óptica verdad / Quería pasar una receta... [foto receta] / Tengo el marco [foto]
           (los mensajes seguidos se juntan y se responden de una vez)
Agente:   Lee la receta, transcribe los valores y le pide al cliente que confirme. Si en la receta
          dice "multifocal", también lo confirma. Responde preguntas con la info de negocio.txt.
           → registra el Pedido #12
Proveedor ◀ "Pedido #12  OD -0.25 -1.00 80° Add +2.00 ... ¿Precio y demora?" + foto de la receta
Proveedor:  "el 12: blue cut 360 mil, antirreflejo 300 mil, 3 días"
Vos       ◀ "1) Multifocal Blue Cut: Gs. 360.000 → Gs. 580.000
             2) Multifocal Antirreflejo: Gs. 300.000 → Gs. 480.000   Respondé OK 12 / PRECIO 12 ... / NO 12"
Vos:        OK 12
Cliente   ◀ presupuesto con las 2 opciones + "con una seña del 50% ya mandamos a preparar el cristal"
Cliente:    "el de antirreflejo nomás" → el agente registra la opción y le indica la seña y cómo pagar
Vos       ◀ "✅ El cliente ACEPTÓ el #12: Multifocal Antirreflejo — Gs. 480.000 (seña Gs. 240.000)"
```

El sistema reconoce quién escribe por el número:

| Quién | Qué pasa con sus mensajes |
|---|---|
| `NUMERO_DUENIO` (vos) | Se interpretan como comandos (ver abajo) |
| `NUMERO_PROVEEDOR` | Claude extrae precios y opciones (también de fotos de listas de precios) y los asigna a los pedidos que esperan precio |
| Cualquier otro número | Lo atiende la secretaria virtual |

Al proveedor se le manda la graduación y la foto de la receta, nunca el nombre ni el teléfono del cliente.

### Lo que adapta a cómo escriben los clientes

- **Varios mensajes seguidos:** espera `ESPERA_SEGUNDOS` (10 por defecto) a que el cliente termine y contesta todo en un solo mensaje.
- **Fotos:** lee las recetas y los armazones. Las fotos de la receta se reenvían al proveedor.
- **Audios:** Claude no escucha audio, así que los audios se transcriben con un servicio aparte (ver Configuración). Si no configurás ese servicio, la secretaria le pide al cliente que lo escriba.
- **Preguntas sobre la óptica** (dónde están, cómo funciona la seña, si hace falta la medida del armazón...): las responde con lo que escribas en `negocio.txt`. Si la respuesta no está ahí, no inventa: te pasa la consulta.

### Comandos del dueño

| Comando | Acción |
|---|---|
| `OK 12` | Envía al cliente los precios sugeridos (costo + `MARGEN_PORCENTAJE`, redondeado) |
| `PRECIO 12 580000 480000` | Envía esos precios (uno por opción, en orden). Acepta `580.000`, `580k` o `580mil` |
| `NO 12 motivo` | Cancela el pedido y le avisa al cliente |
| `REENVIAR 12` | Vuelve a pedir el precio al proveedor |
| `PEDIDOS` | Lista los pedidos abiertos |
| `VER 12` | Muestra el detalle de un pedido |
| `DECIR 12 texto` o `DECIR +595... texto` | Le escribe al cliente desde el número de la óptica |
| `PAUSAR 12` / `REANUDAR 12` | Mientras está en pausa, la secretaria no le responde a ese cliente y te reenvía lo que escribe a vos |

Además te llegan avisos de cada pedido nuevo (con las fotos), de lo que elige el cliente, de los mensajes del proveedor que no se pudieron asignar a un pedido y de los clientes que necesitan atención personal.

## Instalación

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # completá los valores
```

**Completá `negocio.txt`** con la dirección, el horario, las formas de pago de la seña y las respuestas a preguntas frecuentes. Las partes marcadas `[COMPLETAR]` son las que faltan.

### 1. Probalo sin WhatsApp (simulador)

Necesitás solo la API key de Claude (`ANTHROPIC_API_KEY`, se saca en console.anthropic.com):

```bash
export ANTHROPIC_API_KEY=...
python simulador.py
> c: Buen día, quería pasar una receta a ver cuánto me alcanza | foto=receta.jpg
> c: Tengo el marco
> p: el #1 blue cut 360 mil, antirreflejo 300 mil, 3 días
> d: OK 1
> c: el de antirreflejo nomás
```

### 2. Conectalo a WhatsApp (Twilio)

1. Creá una cuenta en Twilio y activá **WhatsApp**. Para probar alcanza el *Sandbox*; para producción, registrá el número de la óptica como WhatsApp Business sender. Ojo: un número registrado en la API **deja de funcionar en la app de WhatsApp del celular**. Por eso podés atender vos mismo con `DECIR` y `PAUSAR`.
2. Completá `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM` y `URL_PUBLICA` en `.env`.
3. Levantá el servidor y exponelo a internet (por ejemplo, con ngrok):
   ```bash
   set -a; source .env; set +a
   gunicorn -w 1 --threads 8 -b 0.0.0.0:8000 optica_agente.app:app
   ngrok http 8000
   ```
4. En Twilio, en la configuración del número o del sandbox, poné como webhook de mensajes entrantes `https://TU-URL/webhook` (método POST).

> Usá **un solo worker** (`-w 1`), porque la espera y el orden de los mensajes de cada número se manejan dentro del proceso.

### Importante: la ventana de 24 h de WhatsApp

WhatsApp solo deja mandar mensajes libres a quien te escribió en las últimas 24 h:
- **El proveedor:** si hace más de 24 h que no le escribe al número de la óptica, la consulta de precio no le llega. Lo más simple es pedirle que mande un mensaje cada mañana. Si no, hay que crear en Twilio una *plantilla aprobada* para la consulta y usarla en `pedidos.solicitar_precio`.
- **El cliente:** si el presupuesto tarda más de 24 h, hace falta una plantilla del tipo "Ya tenemos su presupuesto, respóndanos para verlo".
- **Vos:** escribile al número de la óptica al menos una vez por día, por ejemplo `PEDIDOS`.

## Configuración

Las variables están en `.env.example`. Las principales:

- `MARGEN_PORCENTAJE`: margen que se suma al costo para el precio sugerido (60 % por defecto).
- `REDONDEO`: el precio sugerido se redondea hacia arriba a este múltiplo (Gs. 5.000 por defecto).
- `SENA_PORCENTAJE`: porcentaje de seña (50 %).
- `TRANSCRIPCION_API_KEY`: clave de un servicio que transcribe audios. Sirve cualquiera compatible con la API de OpenAI, por ejemplo OpenAI (Whisper) o Groq (más barato; poné `TRANSCRIPCION_URL=https://api.groq.com/openai/v1/audio/transcriptions` y `TRANSCRIPCION_MODELO=whisper-large-v3`). Tené en cuenta que los audios de los clientes se mandan a ese servicio.
- `CLAUDE_ESFUERZO`: `low`, `medium` o `high`. Con más esfuerzo responde con más cuidado, pero tarda más y cuesta más.

Para cambiar el tono o los datos que pide la secretaria, editá la función `sistema()` en `optica_agente/agente_cliente.py`.

## Detalles técnicos

- Usa el modelo `claude-opus-5-5` con razonamiento adaptativo. Tiene activado el *fallback* del lado del servidor (`fallbacks: "default"`): si el modelo rechaza un pedido por políticas de uso, la API lo reintenta con un modelo de respaldo. Si igual se rechaza, el mensaje te llega a vos.
- Los datos del pedido se registran con una herramienta de esquema estricto, y la respuesta del proveedor se interpreta con *structured outputs* (JSON validado).
- Todo se guarda en SQLite (`optica.db`) y las fotos y audios en `adjuntos/`. Las fotos se sirven en `/adjunto/<token>`, con un token secreto, para que Twilio pueda reenviarlas.
- El webhook le responde a Twilio enseguida y procesa los mensajes en segundo plano.
- Las pruebas usan un Claude falso, así que no consumen la API: `pytest -q`.

## Estructura

```
negocio.txt         información de la óptica para la secretaria (¡completala!)
optica_agente/
  app.py            webhook, agrupado de mensajes, ruteo por número
  agente_cliente.py la secretaria: prompt, herramientas y bucle con Claude
  proveedor.py      interpreta las respuestas del proveedor (texto o foto)
  duenio.py         comandos del dueño
  pedidos.py        textos, precios sugeridos, seña y pasos del flujo
  db.py             SQLite
  whatsapp.py       envío, adjuntos y transcripción de audios
  claude.py         llamadas a la API de Claude
simulador.py        prueba por consola sin WhatsApp
tests/              pruebas del flujo completo
```
