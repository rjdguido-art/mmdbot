"""Lee config.toml y las claves de .env."""

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

USOS = ("charla", "resumen", "dificil")


class ErrorConfig(Exception):
    """La configuración está incompleta o mal escrita."""


@dataclass(frozen=True)
class Modelo:
    nombre: str
    id: str
    url: str
    clave: str = field(repr=False)
    por_minuto: int
    por_dia: int
    tokens_minuto: int
    tokens_dia: int
    extra: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Config:
    token_discord: str = field(repr=False)
    canales: frozenset  # IDs (int) y nombres (str)
    mensajes_historial: int
    cola_maxima: int
    persona_segundos: float
    persona_por_dia: int
    conversacion_segundos: float
    base_jerga: Path
    jerga_tokens: int
    jerga_inicial: tuple[tuple[str, str, bool], ...]  # (palabra, significado, general)
    jerga_dias: float
    jerga_propuestas: int
    jerga_canal: int
    prompt: str
    tokens_entrada: int
    tokens_entrada_dificil: int
    tokens_salida: int
    espera_maxima: float
    base_uso: Path
    modelos: dict[str, Modelo]
    orden: dict[str, list[str]]


def _secreto(nombre: str) -> str:
    valor = os.environ.get(nombre, "").strip()
    if not valor:
        raise ErrorConfig(f"Falta {nombre} en el archivo .env")
    return valor


def _canal(valor):
    return valor if isinstance(valor, int) else valor.lstrip("#").lower()


def _jerga_inicial(ruta: Path) -> tuple[tuple[str, str, bool], ...]:
    try:
        datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
        return tuple(
            (" ".join(t["palabra"].split()), " ".join(t["significado"].split()), t["general"])
            for t in datos.get("termino", [])
        )
    except KeyError as e:
        raise ErrorConfig(f"Falta {e} en un término de {ruta.name}") from e
    except tomllib.TOMLDecodeError as e:
        raise ErrorConfig(f"{ruta.name}: {e}") from e


def cargar(ruta: str | Path = "config.toml") -> Config:
    ruta = Path(ruta).resolve()
    raiz = ruta.parent
    load_dotenv(raiz / ".env")
    try:
        datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
        modelos = {}
        for nombre, m in datos["modelos"].items():
            proveedor = datos["proveedores"][m["proveedor"]]
            modelos[nombre] = Modelo(
                nombre=nombre,
                id=m["id"],
                url=proveedor["url"].rstrip("/"),
                clave=_secreto(proveedor["clave_env"]),
                por_minuto=m["por_minuto"],
                por_dia=m["por_dia"],
                tokens_minuto=m["tokens_minuto"],
                tokens_dia=m["tokens_dia"],
                extra=m.get("extra", {}),
            )
        orden = {uso: datos["orden"][uso] for uso in USOS}
        for uso, nombres in orden.items():
            if not nombres or any(n not in modelos for n in nombres):
                raise ErrorConfig(f"[orden] {uso} está vacío o usa un modelo que no existe")
        discord, respuesta = datos["discord"], datos["respuesta"]
        persona = datos["limite_persona"]
        if persona["segundos"] < 0 or persona["por_dia"] < 1:
            raise ErrorConfig("[limite_persona] segundos no puede ser negativo y por_dia debe ser 1 o más")
        minutos = datos["conversacion"]["minutos"]
        if minutos < 0:
            raise ErrorConfig("[conversacion] minutos no puede ser negativo")
        jerga = datos["jerga"]
        if jerga["dias"] < 0:
            raise ErrorConfig("[jerga] dias no puede ser negativo")
        if not discord["canales"]:
            raise ErrorConfig("[discord] canales está vacío")
        return Config(
            token_discord=_secreto("DISCORD_TOKEN"),
            canales=frozenset(_canal(c) for c in discord["canales"]),
            mensajes_historial=discord["mensajes_historial"],
            cola_maxima=discord["cola_maxima"],
            persona_segundos=persona["segundos"],
            persona_por_dia=persona["por_dia"],
            conversacion_segundos=minutos * 60,
            base_jerga=raiz / jerga["base"],
            jerga_tokens=jerga["tokens"],
            jerga_inicial=_jerga_inicial(raiz / jerga["inicial"]),
            jerga_dias=jerga["dias"],
            jerga_propuestas=jerga["propuestas"],
            jerga_canal=jerga["canal_propuestas"],
            prompt="\n\n".join(
                (raiz / archivo).read_text(encoding="utf-8").strip() for archivo in respuesta["prompts"]
            ),
            tokens_entrada=respuesta["tokens_entrada"],
            tokens_entrada_dificil=respuesta["tokens_entrada_dificil"],
            tokens_salida=respuesta["tokens_salida"],
            espera_maxima=respuesta["espera_maxima"],
            base_uso=raiz / datos["uso"]["base"],
            modelos=modelos,
            orden=orden,
        )
    except KeyError as e:
        raise ErrorConfig(f"Falta {e} en {ruta.name}") from e
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ErrorConfig(str(e)) from e
