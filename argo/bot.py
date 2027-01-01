"""Conexión con Discord: menciones, conversaciones, cola y /estado."""

import asyncio
import logging
import math
from dataclasses import dataclass

import aiohttp
import discord
from discord import app_commands

from .comandos_jerga import PREFIJO, ComandosJerga, callar
from .config import Config
from .contexto import Mensaje, armar
from .conversacion import Clave, Conversaciones, es_despedida
from .estilo import Jerga, armar_glosario
from .limites import Limites
from .llm import ClienteLLM
from .personas import LimitePersonas
from .router import Router, SinCuota, SinRespuesta, clasificar
from .uso import Uso

log = logging.getLogger(__name__)

MAXIMO_DISCORD = 2000
PERMISOS = discord.Permissions(view_channel=True, send_messages=True, read_message_history=True)


@dataclass(frozen=True)
class Pedido:
    """Uno o más mensajes seguidos de una persona, que llevan una sola respuesta."""

    mensajes: list[discord.Message]
    recibido: float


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
    partir = staticmethod(partir)
    duracion = staticmethod(duracion)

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
        self.conversaciones = Conversaciones(config.conversacion_segundos)
        self._pendientes: dict[Clave, list[discord.Message]] = {}
        self._juntando: dict[Clave, asyncio.Task] = {}
        self.cola: asyncio.Queue[Pedido] = asyncio.Queue(config.cola_maxima)
        self.tree = app_commands.CommandTree(self)
        self.tree.add_command(
            app_commands.Command(
                name="estado", description="Modelo en uso y cuota gastada", callback=self._estado
            )
        )
        self.jerga = ComandosJerga(self, Jerga(config.base_jerga))
        self.jerga.registrar(self.tree)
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
        if c.jerga_dias:
            self._tareas.append(asyncio.create_task(self.jerga.cada_semana()))

    async def _registrar_comandos(self) -> None:
        try:
            await self.tree.sync()
        except (discord.DiscordException, aiohttp.ClientError, OSError):
            log.exception("No pude registrar los comandos")

    async def close(self) -> None:
        for tarea in [*self._tareas, *self._juntando.values()]:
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
            canales = [c for c in servidor.text_channels if self.canal_permitido(c)]
            if not canales:
                log.warning("En %s no veo ninguno de los canales configurados", servidor.name)
            else:
                self.jerga.cargar_inicial(servidor.id)
            for canal in canales:
                if canal.permissions_for(servidor.me).is_superset(PERMISOS):
                    log.info("Escucho en #%s de %s", canal.name, servidor.name)
                else:
                    log.warning("Me faltan permisos en #%s de %s", canal.name, servidor.name)

    def canal_permitido(self, canal) -> bool:
        return canal.id in self.config.canales or (
            (getattr(canal, "name", None) or "").lower() in self.config.canales
        )

    def _me_mencionan(self, mensaje: discord.Message) -> bool:
        # Discord sugiere el rol del bot con el mismo nombre, y es fácil elegir ese.
        rol = mensaje.guild.self_role
        return self.user in mensaje.mentions or (rol is not None and rol in mensaje.role_mentions)

    async def on_message(self, mensaje: discord.Message) -> None:
        if mensaje.author.bot or mensaje.guild is None or not self.canal_permitido(mensaje.channel):
            return
        clave = (mensaje.channel.id, mensaje.author.id)
        mencionado = self._me_mencionan(mensaje)
        if self.conversaciones.abierta(clave) or clave in self._pendientes:
            if not mencionado and not self._es_para_mi(mensaje):
                return
            if es_despedida(mensaje.clean_content):
                self._despedir(clave)
                return
            self.conversaciones.renovar(clave)
            if clave in self._pendientes:
                self._pendientes[clave].append(mensaje)
                return
            persona = mensaje.author.id
            if self.personas.espera_corta(persona) and not self.personas.espera_dia(persona):
                self._pendientes[clave] = [mensaje]
                self._juntando[clave] = asyncio.create_task(self._juntar(clave))
                return
        elif not mencionado:
            return
        await self._encolar([mensaje])

    def _es_para_mi(self, mensaje: discord.Message) -> bool:
        """En una conversación: ¿este mensaje sin mención sigue siendo para Argo?"""
        if mensaje.is_system() or not mensaje.clean_content.strip():
            return False
        if mensaje.mention_everyone or mensaje.role_mentions:
            return False
        conocidos = {self.user.id, mensaje.author.id}
        if any(u.id not in conocidos for u in mensaje.mentions):
            return False
        if mensaje.reference is None:
            return True
        # Si no se sabe a quién le responde, mejor no meterse.
        autor = getattr(mensaje.reference.resolved, "author", None)
        return autor is not None and autor.id in conocidos

    def _despedir(self, clave: Clave) -> None:
        self.conversaciones.cerrar(clave)
        self._pendientes.pop(clave, None)
        if tarea := self._juntando.pop(clave, None):
            tarea.cancel()

    async def _juntar(self, clave: Clave) -> None:
        """Espera a que se cumpla la pausa y manda todo lo acumulado como un solo pedido."""
        persona = clave[1]
        while espera := self.personas.espera_corta(persona):
            await asyncio.sleep(espera)
        self._juntando.pop(clave, None)
        try:
            await self._encolar(self._pendientes.pop(clave))
        except discord.DiscordException:
            log.exception("No pude atender mensajes juntados")

    async def _encolar(self, mensajes: list[discord.Message]) -> None:
        mensaje = mensajes[-1]
        espera, avisar = self.personas.revisar(mensaje.author.id)
        if espera:
            if avisar:
                await self._enviar(mensaje, f"Suave, maje, llegaste a tu límite. Probá en {duracion(espera)}.")
            return
        try:
            self.cola.put_nowait(Pedido(mensajes, self.conversaciones.ahora()))
        except asyncio.QueueFull:
            await self._enviar(mensaje, "Tengo la cola llena, maje. Probá en un ratito.")

    async def _atender(self) -> None:
        """Un mensaje a la vez: así la cuota se calcula sin carreras."""
        while True:
            pedido = await self.cola.get()
            try:
                await self._responder(pedido)
            except Exception:
                log.exception("No pude atender un mensaje")

    async def _responder(self, pedido: Pedido) -> None:
        c = self.config
        mensaje = pedido.mensajes[-1]
        ids = {m.id for m in pedido.mensajes}
        actual = Mensaje(
            mensaje.author.display_name, "\n".join(m.clean_content for m in pedido.mensajes)
        )
        respondio = False
        try:
            async with mensaje.channel.typing():
                tipo = clasificar(actual.texto)
                historial = [
                    self._convertir(m)
                    async for m in mensaje.channel.history(limit=c.mensajes_historial, before=mensaje)
                    if m.id not in ids and self._sirve_de_contexto(m)
                ]
                historial.reverse()
                maximo = c.tokens_entrada if tipo == "charla" else c.tokens_entrada_dificil
                glosario = armar_glosario(
                    self.jerga.base.aprobados(mensaje.guild.id),
                    "\n".join(m.texto for m in [*historial, actual]),
                    c.jerga_tokens,
                )
                texto = await self.router.responder(
                    armar(c.prompt, historial, actual, maximo, glosario), tipo
                )
                respondio = True
        except SinCuota as e:
            texto = f"Se me acabó la cuota por ahora. Probá en {duracion(e.segundos)}."
        except SinRespuesta:
            texto = "Los modelos no me están respondiendo. Probá más tarde."
        await self._enviar(mensaje, texto)
        if respondio:
            self.conversaciones.abrir((mensaje.channel.id, mensaje.author.id), pedido.recibido)

    def _sirve_de_contexto(self, m: discord.Message) -> bool:
        if m.author == self.user:
            return not m.clean_content.startswith(PREFIJO)
        return not m.author.bot

    def _convertir(self, m: discord.Message) -> Mensaje:
        return Mensaje(m.author.display_name, m.clean_content, m.author == self.user)

    async def _enviar(self, mensaje: discord.Message, texto: str) -> None:
        referencia = mensaje.to_reference(fail_if_not_exists=False)
        for i, parte in enumerate(partir(texto)):
            await mensaje.channel.send(parte, reference=referencia if i == 0 else None)

    async def _estado(self, interaccion: discord.Interaction) -> None:
        permitido = interaccion.channel is not None and self.canal_permitido(interaccion.channel)
        if permitido:
            await interaccion.response.send_message(self.texto_estado(), ephemeral=True)
        else:
            await callar(interaccion)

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
