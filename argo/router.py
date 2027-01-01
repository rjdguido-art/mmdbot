"""Elige un solo modelo por mensaje y pasa al siguiente si falla."""

import asyncio
import logging
import re
import time

from .config import Modelo
from .contexto import estimar_tokens
from .limites import Limites
from .llm import ErrorModelo, LimiteAlcanzado
from .texto import plano
from .uso import Uso

log = logging.getLogger(__name__)

_RESUMEN = re.compile(r"\b(resum\w*|extrae\w*)\b")
_DIFICIL = re.compile(
    r"\b(explic\w*|analiz\w*|compar[aeo]\w*|calcul\w*|demostra\w*|program[ae]\w*|codigo|paso a paso)\b"
)


class SinRespuesta(Exception):
    """Ningún modelo pudo responder."""


class SinCuota(SinRespuesta):
    """Todos los modelos disponibles están en su límite."""

    def __init__(self, segundos: float):
        super().__init__(f"sin cuota por {segundos:.0f} s")
        self.segundos = segundos


def clasificar(texto: str) -> str:
    """Reglas simples: usar un modelo para decidir gastaría cuota."""
    simple = plano(texto)
    if _RESUMEN.search(simple):
        return "resumen"
    if "```" in texto or len(texto) > 600 or _DIFICIL.search(simple):
        return "dificil"
    return "charla"


class Router:
    def __init__(self, modelos: dict[str, Modelo], orden: dict[str, list[str]], limites: Limites,
                 uso: Uso, llm, tokens_salida: int, espera_maxima: float,
                 reloj=time.time, dormir=asyncio.sleep):
        self._modelos = modelos
        self._orden = orden
        self._limites = limites
        self._uso = uso
        self._llm = llm
        self._salida = tokens_salida
        self._espera_maxima = espera_maxima
        self._reloj = reloj
        self._dormir = dormir
        self._turno = asyncio.Lock()

    async def responder(self, mensajes: list[dict], tipo: str) -> str:
        """De a uno: la charla, /ensenar y la tarea semanal comparten la misma cuota."""
        async with self._turno:
            return await self._responder(mensajes, tipo)

    async def _responder(self, mensajes: list[dict], tipo: str) -> str:
        tokens = sum(estimar_tokens(m["content"]) for m in mensajes) + self._salida
        limite = self._reloj() + self._espera_maxima
        candidatos = [self._modelos[n] for n in self._orden[tipo]]

        while candidatos:
            esperas = [(self._limites.espera(m, tokens), m) for m in candidatos]
            modelo = next((m for espera, m in esperas if espera <= 0), None)
            if modelo is None:
                menor = min(espera for espera, _ in esperas)
                if self._reloj() + menor > limite:
                    raise SinCuota(menor)
                log.info("Todos los modelos en su límite; espero %.1f s", menor)
                await self._dormir(menor + 0.05)
                continue
            try:
                r = await self._llm.completar(modelo, mensajes, self._salida)
            except LimiteAlcanzado as e:
                log.warning("%s: %s", modelo.nombre, e)
                self._limites.bloquear(modelo, e.segundos)
            except ErrorModelo as e:
                log.warning("%s falló: %s", modelo.nombre, e)
                self._uso.registrar(modelo.nombre, 0)
                candidatos.remove(modelo)
            else:
                self._uso.registrar(modelo.nombre, tokens if r.tokens is None else r.tokens)
                log.info("Respondió %s (%s)", modelo.nombre, tipo)
                return r.texto
        raise SinRespuesta("fallaron todos los modelos")
