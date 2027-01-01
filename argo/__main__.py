import sys

import discord

from .bot import Argo
from .config import ErrorConfig, cargar


def main() -> None:
    try:
        config = cargar()
        Argo(config).run(config.token_discord, root_logger=True)
    except ErrorConfig as e:
        sys.exit(f"Error de configuración: {e}")
    except discord.LoginFailure:
        sys.exit("Discord rechazó el token. Revisá DISCORD_TOKEN en .env")
    except discord.PrivilegedIntentsRequired:
        sys.exit("Activá 'Message Content Intent' en el portal de Discord, sección Bot")


if __name__ == "__main__":
    main()
