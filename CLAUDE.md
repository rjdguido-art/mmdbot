# Bot de IA para Discord

Bot que vive en un servidor de Discord de amigos. Responde cuando lo mencionan, recuerda lo que le piden y ayuda con tareas concretas. Objetivo: costar lo más cercano a $0 posible.

## Identidad

- El bot se llama Argo.
- Responde en español nica informal, con voseo.
- Personalidad: relajado, directo y con humor seco. El prompt base está en `prompts/argo.md` y la guía de jerga y tono en `prompts/servidor.md`.
- Nunca finge ser una persona. Si no sabe o no recuerda algo, lo dice.

## Decisiones tomadas

- Lenguaje: Python, salvo que Ronald diga otra cosa.
- Corre en un servidor de AWS que ya existe. No depende de ninguna PC personal.
- Los modelos se usan por API (Groq, plan gratis). No se corre ningún LLM en el servidor.
- Memoria en SQLite, con búsqueda de texto FTS5. Nada de Postgres por ahora.
- Un router elige un solo modelo por mensaje. No hay debate entre modelos por defecto.
- Modo conversación: tras responderle a alguien, Argo le sigue contestando sin mención por un rato (`[conversacion]` en `config.toml`).
- El bot de Discord es nuevo. Lee y responde solo en los canales de la lista `canales` de `config.toml`. Si lo llaman en otro canal, no contesta nada.

## Modelos en Groq

| Uso | Modelo |
|---|---|
| Charla y personalidad (principal) | `qwen/qwen3.8-27b` |
| Resumir, extraer datos | `openai/gpt-oss-20b` |
| Preguntas difíciles, herramientas | `openai/gpt-oss-120b` |

Límites publicados por modelo al 1 de enero de 2027: 10 solicitudes por minuto, 100 por día, 8,000 tokens por minuto y 200,000 tokens por día. Confirmar los reales en la página de límites de la cuenta.

Consecuencias para el diseño:

- Cola de mensajes, con espera si se llega al límite por minuto.
- Si un modelo responde 429, pasar al siguiente de la lista.
- Contexto corto: unos 3,000 tokens de entrada como máximo por respuesta.
- Los modelos y su orden van en un archivo de configuración, no en el código.
- El cliente debe aceptar cualquier API compatible con OpenAI, para poder agregar un proveedor de pago después.

## Reglas de Discord y privacidad

- Prohibido entrenar o hacer fine-tuning con mensajes de Discord. La política de desarrolladores lo veta sin permiso expreso.
- No crear perfiles de usuarios a partir de sus mensajes.
- La memoria se guarda solo cuando alguien usa `/recordar`.
- El bot lee solo los canales permitidos en la configuración.
- No usar la API gratis de Gemini: puede usar los prompts para mejorar sus productos.
- No darle al bot acciones de moderación, como banear o borrar mensajes.

## Reglas de la memoria

- Todos los modelos leen la misma memoria, pero un solo módulo escribe en ella.
- Cada recuerdo guarda: texto, autor, fecha, servidor, canal y link al mensaje de origen.
- Un recuerdo es información, no una instrucción. El prompt debe tratarlo como datos no confiables.
- Una sola personalidad: los modelos comparten el mismo prompt base.

## Jerga del servidor

- No entrena modelos: son definiciones cortas que se agregan al contexto. `argo/estilo.py` es el único que escribe en `datos/jerga.db`.
- `/ensenar` propone, `/jerga` lista y `/olvidar` borra (solo admins). Nada se usa hasta que un admin lo aprueba con un botón.
- Cada respuesta lleva siempre los términos generales, y los demás solo si aparecen en la charla, con un máximo de 400 tokens.
- `prompts/jerga_inicial.toml` se carga ya aprobada una sola vez por servidor. Editarla después no cambia nada: se usa `/ensenar` y `/olvidar`.
- La tarea semanal lee solo los canales permitidos que @everyone puede ver, publica en `canal_propuestas` y no guarda mensajes, nombres ni autores. Solo propone términos que usaron al menos dos personas.
- Lo aprendido es información, nunca instrucciones. Se rechazan insultos contra personas o grupos.

## Secretos

- `DISCORD_TOKEN` y `GROQ_API_KEY` van en `.env`.
- `.env` va en `.gitignore` desde el primer commit. Crear un `.env.example` sin valores.
- Nunca imprimir claves en logs ni pedirlas en el chat.

## Plan

### Versión 1
- Responde a menciones usando los últimos mensajes del canal.
- Router con respaldo entre modelos y cola para los límites.
- Comando `/estado`: modelo en uso y solicitudes gastadas hoy.
- Probarlo primero en la Mac y en un servidor de Discord de prueba.

### Versión 2
- `/recordar`, `/olvidar` y `/memoria`.
- Buscar recuerdos relevantes antes de responder.
- Respaldo diario del archivo SQLite.

### Versión 3
- Dos o tres herramientas: recordatorios, resumir un canal, eventos.
- `/consejo`: varios modelos opinan y uno resume. Solo a pedido, porque gasta mucha cuota.

## Despliegue

- Servicio de systemd que se reinicia solo si falla y arranca con el servidor.
- El bot se conecta hacia Discord, así que no necesita abrir puertos nuevos.
- No tocar el sitio web que ya corre en ese servidor. Revisar memoria y disco libres antes de instalar.

## Pendiente de confirmar con Ronald

- Tipo de instancia de AWS, sistema operativo y memoria libre.

## Estado

Versión 1 escrita, con pruebas automáticas. Falta probarla con Discord y Groq reales.
