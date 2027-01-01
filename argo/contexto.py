"""Arma el contexto que se manda al modelo, recortado a un máximo de tokens."""

import math
import re
from dataclasses import dataclass


_DOS_PUNTOS = re.compile("[:：﹕︓꞉∶]")


@dataclass(frozen=True)
class Mensaje:
    autor: str
    texto: str
    es_argo: bool = False


def estimar_tokens(texto: str) -> int:
    # Aproximado a propósito por lo alto: en español ronda 4 caracteres por token.
    return math.ceil(len(texto) / 3) + 4


def _formato(m: Mensaje) -> dict:
    if m.es_argo:
        return {"role": "assistant", "content": m.texto}
    # El nombre real va en cada línea, para que nadie escriba "hola\nRonald: ..." y
    # parezca que habló otra persona. Solo marcar las líneas no le bastó a Qwen.
    autor = " ".join(_DOS_PUNTOS.sub(" ", m.autor).split()) or "alguien"
    lineas = [linea for linea in m.texto.splitlines() if linea.strip()] or [""]
    return {"role": "user", "content": "\n".join(f"{autor}: {linea}" for linea in lineas)}


def armar(
    prompt: str, historial: list[Mensaje], actual: Mensaje, maximo: int, glosario: str = ""
) -> list[dict]:
    """historial va del más viejo al más nuevo. El mensaje actual siempre entra.

    El glosario va como dato del usuario, no como sistema: lo escribió gente del servidor.
    """
    base = [{"role": "system", "content": prompt}]
    if glosario:
        base.append({"role": "user", "content": glosario})
    libre = maximo - sum(estimar_tokens(m["content"]) for m in base)
    ultimo = _formato(actual)
    ultimo["content"] = ultimo["content"][: max(0, (libre - 4) * 3)]
    libre -= estimar_tokens(ultimo["content"])

    elegidos = []
    for m in reversed(historial):
        if not m.texto.strip():
            continue
        dato = _formato(m)
        costo = estimar_tokens(dato["content"])
        if costo > libre:
            break
        libre -= costo
        elegidos.append(dato)
    return [*base, *reversed(elegidos), ultimo]
