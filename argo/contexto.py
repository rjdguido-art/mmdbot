"""Arma el contexto que se manda al modelo, recortado a un máximo de tokens."""

import math
from dataclasses import dataclass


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
    autor = " ".join(m.autor.split())
    return {"role": "user", "content": f"{autor}: {m.texto}"}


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
