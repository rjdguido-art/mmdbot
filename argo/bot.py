"""Conexión con Discord: menciones, cola y /estado."""

import asyncio
import logging
import math

import aiohttp
import discord
from discord import app_commands

from .config import Config
from .contexto import Mensaje, armar
from .limites import Limites
from .llm import ClienteLLM
from .personas import LimitePersonas
from .router import Router, SinCuota, SinRespuesta, clasificar
from .uso import Uso

log = logging.getLogger(__name__)

MAXIMO_DISCORD = 2000
PERMISOS = discord.Permissions(view_channel=True, send_messages=True, read_message_history=True)


def partir(texto: str, maximo: int = MAXIMO_DISCORD) -> list[str]:
    """Divide un texto largo, de preferencia en un salto de línea o espacio."""
    partes = []
    while len(texto) > maximo:
        corte = texto.rfind("\n", 1, maximo)
        if corte < maximo // 2:
            corte = texto.rfind(" ", 1, maximo)
        if corte < maximo // 2:
            corte = maximo
        partes.append(texto[:corte].rstrip())
        texto = texto[corte:].lstrip()
    if texto:
        partes.append(texto)
    return partes


def duracion(segundos: float) -> str:
    if segundos < 60:
        return f"{math.ceil(segundos)} s"
    minutos = round(segundos / 60)
    return f"{minutos} min" if minutos < 60 else f"{round(minutos / 60)} h"


class Argo(discord.Client):
    def __init__(self, config: Config):
        intents = discord.Intents(guilds=True, guild_messages=True, message_content=True)
        super().__init__(
            intents=intents,
            # Argo nunca menciona a nadie, aunque el modelo escriba @everyone.
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self.config = config
        self.uso = Uso(config.base_uso)
        self.personas = LimitePersonas(config.persona_segundos, config.persona_por_dia)
        self.cola: asyncio.Queue[discord.Message] = asyncio.Queue(config.cola_maxima)
        self.tree = app_commands.CommandTree(self)
        self.tree.add_command(
            app_commands.Command(
                name="estado", description="Modelo en uso y cuota gastada", callback=self._estado
            )
        )
        self._sesion: aiohttp.ClientSession | None = None
        self._tareas: list[asyncio.Task] = []

    async def setup_hook(self) -> None:
        c = self.config
        self._sesion = aiohttp.ClientSession()
        self.router = Router(
            c.modelos, c.orden, Limites(self.uso), self.uso, ClienteLLM(self._sesion),
            c.tokens_salida, c.espera_maxima,
        )
        # Registrar los comandos va aparte: si Discord lo limita por reinicios
        # seguidos, puede tardar, y Argo no debe quedarse sin conectar por eso.
        self._tareas = [
            asyncio.create_task(self._atender()),
            asyncio.create_task(self._registrar_comandos()),
        ]

    async def _registrar_comandos(self) -> None:
        try:
            await self.tree.sync()
        except (discord.DiscordException, aiohttp.ClientError, OSError):
            log.exception("No pude registrar los comandos")

    async def close(self) -> None:
        for tarea in self._tareas:
            tarea.cancel()
        await super().close()
        if self._sesion:
            await self._sesion.close()

    async def on_ready(self) -> None:
        log.info("Conectado como %s", self.user)
        if not self.guilds:
            url = discord.utils.oauth_url(
                self.application_id, permissions=PERMISOS, scopes=("bot", "applications.commands")
            )
            log.warning("Todavía no estoy en ningún servidor. Invitame con: %s", url)
        for servidor in self.guilds:
            canales = [c for c in servidor.text_channels if self._permitido(c)]
            if not canales:
                log.warning("En %s no veo ninguno de los canales configurados", servidor.name)
            for canal in canales:
                if canal.permissions_for(servidor.me).is_superset(PERMISOS):
                    log.info("Escucho en #%s de %s", canal.name, servidor.name)
                else:
                    log.warning("Me faltan permisos en #%s de %s", canal.name, servidor.name)

    def _permitido(self, canal) -> bool:
        return canal.id in self.config.canales or (
            (getattr(canal, "name", None) or "").lower() in self.config.canales
        )

    def _me_mencionan(self, mensaje: discord.Message) -> bool:
        # Discord sugiere el rol del bot con el mismo nombre, y es fácil elegir ese.
        rol = mensaje.guild.self_role
        return self.user in mensaje.mentions or (rol is not None and rol in mensaje.role_mentions)

    async def on_message(self, mensaje: discord.Message) -> None:
        if mensaje.author.bot or mensaje.guild is None or not self._permitido(mensaje.channel):
            return
        if not self._me_mencionan(mensaje):
            return
        espera, avisar = self.personas.revisar(mensaje.author.id)
        if espera:
            if avisar:
                await self._enviar(mensaje, f"Suave, maje, llegaste a tu límite. Probá en {duracion(espera)}.")
            return
        try:
            self.cola.put_nowait(mensaje)
        except asyncio.QueueFull:
            await self._enviar(mensaje, "Tengo la cola llena, maje. Probá en un ratito.")

    async def _atender(self) -> None:
        """Un mensaje a la vez: así la cuota se calcula sin carreras."""
        while True:
            mensaje = await self.cola.get()
            try:
                await self._responder(mensaje)
            except Exception:
                log.exception("No pude atender un mensaje")

    async def _responder(self, mensaje: discord.Message) -> None:
        c = self.config
        try:
            async with mensaje.channel.typing():
                tipo = clasificar(mensaje.clean_content)
                historial = [
                    self._convertir(m)
                    async for m in mensaje.channel.history(limit=c.mensajes_historial, before=mensaje)
                    if not m.author.bot or m.author == self.user
                ]
                historial.reverse()
                maximo = c.tokens_entrada if tipo == "charla" else c.tokens_entrada_dificil
                texto = await self.router.responder(
                    armar(c.prompt, historial, self._convertir(mensaje), maximo), tipo
                )
        except SinCuota as e:
            texto = f"Se me acabó la cuota por ahora. Probá en {duracion(e.segundos)}."
        except SinRespuesta:
            texto = "Los modelos no me están respondiendo. Probá más tarde."
        await self._enviar(mensaje, texto)

    def _convertir(self, m: discord.Message) -> Mensaje:
        return Mensaje(m.author.display_name, m.clean_content, m.author == self.user)

    async def _enviar(self, mensaje: discord.Message, texto: str) -> None:
        referencia = mensaje.to_reference(fail_if_not_exists=False)
        for i, parte in enumerate(partir(texto)):
            await mensaje.channel.send(parte, reference=referencia if i == 0 else None)

    async def _estado(self, interaccion: discord.Interaction) -> None:
        permitido = interaccion.channel is not None and self._permitido(interaccion.channel)
        texto = self.texto_estado() if permitido else "No estoy habilitado en este canal."
        await interaccion.response.send_message(texto, ephemeral=True)

    def texto_estado(self) -> str:
        ultimo = self.uso.ultimo_modelo()
        principal = self.config.orden["charla"][0]
        lineas = [
            f"**Modelo principal:** {principal}",
            f"**Último que respondió:** {ultimo or 'ninguno todavía'}",
            f"**En cola:** {self.cola.qsize()}",
            "**Gastado en las últimas 24 h:**",
        ]
        for m in self.config.modelos.values():
            solicitudes, tokens = self.uso.total_dia(m.nombre)
            lineas.append(
                f"- {m.nombre}: {solicitudes}/{m.por_dia} solicitudes, {tokens:,}/{m.tokens_dia:,} tokens"
            )
        return "\n".join(lineas)
