"""Cliente mínimo para cualquier API compatible con OpenAI."""

import asyncio
import re
from dataclasses import dataclass

import aiohttp

from .config import Modelo

ESPERA_SIN_DATO = 30.0  # si un 429 no dice cuánto esperar
_PENSAMIENTO = re.compile(r"<think>.*?(</think>|\Z)", re.DOTALL)


class ErrorModelo(Exception):
    """El modelo no dio una respuesta útil; conviene probar con otro."""


class LimiteAlcanzado(Exception):
    """El proveedor respondió 429."""

    def __init__(self, segundos: float):
        super().__init__(f"429, esperar {segundos:.0f} s")
        self.segundos = segundos


@dataclass(frozen=True)
class Respuesta:
    texto: str
    tokens: int | None  # None si el proveedor no lo informa


def _segundos(valor: str | None) -> float:
    try:
        return max(0.0, float(valor))
    except (TypeError, ValueError):
        return ESPERA_SIN_DATO


class ClienteLLM:
    def __init__(self, sesion: aiohttp.ClientSession, tiempo_maximo: float = 30):
        self._sesion = sesion
        self._tiempo = aiohttp.ClientTimeout(total=tiempo_maximo)

    async def completar(self, m: Modelo, mensajes: list[dict], tokens_salida: int) -> Respuesta:
        cuerpo = {
            "model": m.id,
            "messages": mensajes,
            "max_completion_tokens": tokens_salida,
            **m.extra,
        }
        try:
            async with self._sesion.post(
                f"{m.url}/chat/completions",
                json=cuerpo,
                headers={"Authorization": f"Bearer {m.clave}"},
                timeout=self._tiempo,
            ) as r:
                if r.status == 429:
                    raise LimiteAlcanzado(_segundos(r.headers.get("retry-after")))
                if r.status != 200:
                    # Solo el código: el cuerpo del error puede repetir datos privados.
                    raise ErrorModelo(f"HTTP {r.status}")
                datos = await r.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
            raise ErrorModelo(type(e).__name__) from e

        try:
            texto = datos["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as e:
            raise ErrorModelo("respuesta con formato inesperado") from e
        texto = _PENSAMIENTO.sub("", texto).strip()
        if not texto:
            raise ErrorModelo("respuesta vacía")
        return Respuesta(texto, (datos.get("usage") or {}).get("total_tokens"))
