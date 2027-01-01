# mmdbot

Argo, un bot de IA para un servidor de Discord de amigos. Responde cuando lo mencionan en los canales permitidos y sigue la conversación con esa persona por 2 minutos. El diseño y las reglas están en [CLAUDE.md](CLAUDE.md).

## Configurarlo

1. En el [portal de Discord](https://discord.com/developers/applications), sección **Bot**: activá **Message Content Intent** y copiá el token.
2. Copiá `.env.example` a `.env` y poné ahí `DISCORD_TOKEN` y `GROQ_API_KEY`. Ese archivo no se sube a git.
3. Revisá los canales, modelos y límites en `config.toml`.

## Correrlo

Necesita Python 3.11 o más nuevo.

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m argo
```

Si el bot no está en ningún servidor, al arrancar muestra el link para invitarlo.

## Pruebas

```sh
.venv/bin/pytest
```
