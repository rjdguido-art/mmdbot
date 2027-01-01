"""Utilidades de texto."""

import unicodedata

_VIRGULILLA = "\u0303"


def plano(texto: str) -> str:
    """Minúsculas y sin tildes, pero con ñ: "año" y "ano" no son lo mismo."""
    descompuesto = unicodedata.normalize("NFD", texto.lower())
    limpio = "".join(c for c in descompuesto if c == _VIRGULILLA or not unicodedata.combining(c))
    return unicodedata.normalize("NFC", limpio)
