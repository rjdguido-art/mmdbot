"""La jerga en Discord: /ensenar, /jerga, /olvidar, botones y tarea semanal."""

import asyncio
import logging
import random
import re
import time
from datetime import timedelta

import discord
from discord import app_commands

from . import estilo
from .router import SinRespuesta
from .uso import DIA

log = logging.getLogger(__name__)

# Argo excluye del contexto sus propios mensajes que empiecen así: una propuesta
# sin aprobar no debe llegarle al modelo por el historial.
PREFIJO = "📖 Jerga · "
CADA_CUANTO_MIRAR = 6 * 3600
MENSAJES_POR_CANAL = 500

_BOTONES = {
    "aprobar": ("Aprobar", discord.ButtonStyle.success),
    "general": ("Aprobar como general", discord.ButtonStyle.primary),
    "rechazar": ("Rechazar", discord.ButtonStyle.danger),
}


async def callar(interaccion: discord.Interaction) -> None:
    """Cierra un comando o botón sin dejar nada a la vista.

    Sin esto, Discord le mostraría un error a quien lo usó.
    """
    if interaccion.type is discord.InteractionType.component:
        await interaccion.response.defer()
    else:
        await interaccion.response.defer(ephemeral=True, thinking=True)
        await interaccion.delete_original_response()


def _mostrar(termino: str, significado: str) -> str:
    esc = discord.utils.escape_markdown
    return f"**{esc(termino)}**: {esc(significado)}"


class BotonJerga(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"jerga:(?P<accion>aprobar|general|rechazar):(?P<id>\d+)",
):
    """Guarda sus datos en el custom_id, así sigue sirviendo después de un reinicio."""

    def __init__(self, accion: str, id_: int):
        texto, color = _BOTONES[accion]
        super().__init__(
            discord.ui.Button(label=texto, style=color, custom_id=f"jerga:{accion}:{id_}")
        )
        self.accion = accion
        self.id_termino = id_

    @classmethod
    async def from_custom_id(cls, interaction, item, match: re.Match, /):
        return cls(match["accion"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.client.jerga.resolver(interaction, self.accion, self.id_termino)


def _vista(id_: int) -> discord.ui.View:
    vista = discord.ui.View(timeout=None)
    for accion in _BOTONES:
        vista.add_item(BotonJerga(accion, id_))
    return vista


class ComandosJerga:
    def __init__(self, bot, base: estilo.Jerga, reloj=time.time):
        self._bot = bot
        self.base = base
        self._reloj = reloj

    def registrar(self, tree: app_commands.CommandTree) -> None:
        self._bot.add_dynamic_items(BotonJerga)
        ensenar = app_commands.Command(
            name="ensenar", description="Proponé un término de jerga; un admin lo aprueba",
            callback=self._ensenar,
        )
        jerga = app_commands.Command(
            name="jerga", description="Lista la jerga aprobada", callback=self._listar
        )
        olvidar = app_commands.Command(
            name="olvidar", description="Borra un término de la jerga (solo admins)",
            callback=self._olvidar,
        )
        olvidar.default_permissions = discord.Permissions(administrator=True)
        for comando in (ensenar, jerga, olvidar):
            comando.guild_only = True
            tree.add_command(comando)

    def cargar_inicial(self, servidor: int) -> None:
        nuevos = self.base.cargar_inicial(servidor, self._bot.config.jerga_inicial)
        if nuevos is not None:
            log.info("Jerga inicial cargada: %d términos", nuevos)

    async def _permitido(self, interaccion: discord.Interaction, admin: bool = False) -> bool:
        if interaccion.guild_id is None or not self._bot.canal_permitido(interaccion.channel):
            await callar(interaccion)
            return False
        if admin and not interaccion.permissions.administrator:
            await interaccion.response.send_message(
                "Eso solo lo puede hacer un admin.", ephemeral=True
            )
            return False
        return True

    @app_commands.describe(termino="Palabra o frase", significado="Qué quiere decir")
    async def _ensenar(
        self,
        interaccion: discord.Interaction,
        termino: app_commands.Range[str, 2, estilo.MAX_TERMINO],
        significado: app_commands.Range[str, 3, estilo.MAX_SIGNIFICADO],
    ) -> None:
        if not await self._permitido(interaccion):
            return
        termino, significado = estilo.una_linea(termino), estilo.una_linea(significado)
        servidor = interaccion.guild_id
        problema = None
        if motivo := estilo.motivo_rechazo(termino, significado):
            problema = f"No lo puedo guardar: {estilo.MOTIVOS[motivo]}."
        elif self.base.lleno(servidor):
            problema = "Hay muchas propuestas pendientes. Que un admin revise algunas primero."
        else:
            # Revisar gasta cuota, así que cuenta en el límite de la persona.
            espera, _ = self._bot.personas.revisar(interaccion.user.id)
            if espera:
                problema = f"Llegaste a tu límite. Probá en {self._bot.duracion(espera)}."
        if problema:
            await interaccion.response.send_message(problema, ephemeral=True)
            return

        await interaccion.response.defer(ephemeral=True, thinking=True)
        try:
            [motivo] = await estilo.revisar(self._bot.router, [(termino, significado)])
        except SinRespuesta:
            motivo = "sin_revision"
        if motivo == "sin_revision":
            texto = "No pude revisarlo ahora. Probá más tarde."
        elif motivo:
            texto = f"No lo puedo guardar: {estilo.MOTIVOS[motivo]}."
        elif await self._publicar(interaccion.channel, servidor, termino, significado):
            texto = "Listo, quedó pendiente hasta que un admin lo apruebe."
        else:
            texto = "Ese término ya está pendiente de aprobación."
        await interaccion.edit_original_response(content=texto)

    async def _publicar(self, canal, servidor: int, termino: str, significado: str) -> bool:
        id_ = self.base.proponer(servidor, termino, significado)
        if id_ is None:
            return False
        try:
            await canal.send(
                f"{PREFIJO}Propuesta\n{_mostrar(termino, significado)}", view=_vista(id_)
            )
        except discord.DiscordException:
            self.base.retirar(id_)
            raise
        return True

    async def _listar(self, interaccion: discord.Interaction) -> None:
        if not await self._permitido(interaccion):
            return
        terminos = self.base.aprobados(interaccion.guild_id)
        lineas = [
            _mostrar(t.termino, t.significado) + (" (general)" if t.general else "") for t in terminos
        ]
        partes = self._bot.partir("\n".join(lineas) or "Todavía no hay jerga aprobada.")
        await interaccion.response.send_message(partes[0], ephemeral=True)
        for parte in partes[1:]:
            await interaccion.followup.send(parte, ephemeral=True)

    @app_commands.describe(termino="Término que hay que borrar")
    async def _olvidar(self, interaccion: discord.Interaction, termino: str) -> None:
        if not await self._permitido(interaccion, admin=True):
            return
        borrado = self.base.olvidar(interaccion.guild_id, estilo.una_linea(termino))
        texto = "Listo, olvidado." if borrado else "No conozco ese término."
        await interaccion.response.send_message(texto, ephemeral=True)

    async def resolver(self, interaccion: discord.Interaction, accion: str, id_: int) -> None:
        if not await self._permitido(interaccion, admin=True):
            return
        t = self.base.pendiente(id_)
        if t is None or t.servidor != interaccion.guild_id:
            texto = "Esta propuesta ya no está pendiente."
        elif accion == "rechazar":
            self.base.rechazar(id_)
            texto = "Propuesta rechazada."
        else:
            self.base.aprobar(id_, general=accion == "general")
            texto = f"Aprobado\n{_mostrar(t.termino, t.significado)}"
        await interaccion.response.edit_message(content=PREFIJO + texto, view=None)

    # --- tarea semanal

    async def cada_semana(self) -> None:
        await self._bot.wait_until_ready()
        while True:
            for servidor in self._bot.guilds:
                try:
                    await self.revisar_servidor(servidor)
                except SinRespuesta:
                    log.warning("Sin modelos para la tarea semanal; pruebo más tarde")
                except Exception:
                    log.exception("Falló la tarea semanal")
            await asyncio.sleep(CADA_CUANTO_MIRAR)

    async def revisar_servidor(self, servidor: discord.Guild) -> None:
        c = self._bot.config
        ultima = self.base.ultima_revision(servidor.id)
        if ultima is None:
            # Primera vez: empieza a contar. Así un reinicio sin volumen no la dispara.
            self.base.marcar_revision(servidor.id)
            return
        if self._reloj() - ultima < c.jerga_dias * DIA:
            return
        canales = [
            canal for canal in servidor.text_channels
            if self._bot.canal_permitido(canal)
            # Lo que se aprende lo ve todo el servidor: nada puede salir de un canal privado.
            and canal.permissions_for(servidor.default_role).view_channel
            and canal.permissions_for(servidor.me).view_channel
            and canal.permissions_for(servidor.me).read_message_history
        ]
        destino = servidor.get_channel(c.jerga_canal)
        if destino is None or not self._bot.canal_permitido(destino):
            log.warning("Tarea semanal: no encuentro canal_propuestas entre los canales permitidos")
            return
        if not canales or self.base.lleno(servidor.id):
            return

        mensajes, nombres = [], set()
        desde = discord.utils.utcnow() - timedelta(days=c.jerga_dias)
        for canal in canales:
            async for m in canal.history(limit=MENSAJES_POR_CANAL, after=desde, oldest_first=False):
                if m.author.bot or m.is_system():
                    continue
                mensajes.append((m.author.id, m.content))
                for persona in (m.author, *m.mentions):
                    nombres |= _nombres(persona)
        random.shuffle(mensajes)

        propuestas = await estilo.buscar_propuestas(
            self._bot.router, mensajes, nombres,
            lambda termino: self.base.conocido(servidor.id, termino),
            c.jerga_propuestas, c.tokens_entrada_dificil,
        )
        self.base.marcar_revision(servidor.id)
        for termino, significado in propuestas:
            await self._publicar(destino, servidor.id, termino, significado)
        log.info("Tarea semanal: %d propuestas", len(propuestas))


def _nombres(persona) -> set[str]:
    """Nombres visibles de una persona y sus partes, para quitarlos del texto."""
    nombres = set()
    for nombre in (persona.name, persona.global_name, persona.display_name):
        if nombre:
            nombres.add(nombre)
            nombres.update(re.findall(r"[^\W\d_]{3,}", nombre))
    return {n for n in nombres if len(n) >= 3}
