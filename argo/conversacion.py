"""Modo conversación: con quién está hablando Argo y hasta cuándo."""

import re
import time
import unicodedata

Clave = tuple[int, int]  # (canal, persona)

_DESPEDIDA = re.compile(r"\b(gracias|chau)[\s,.!]*@?argo\b")


def es_despedida(texto: str) -> bool:
    plano = unicodedata.normalize("NFD", texto.lower())
    return bool(_DESPEDIDA.search("".join(c for c in plano if not unicodedata.combining(c))))


class Conversaciones:
    def __init__(self, segundos: float, reloj=time.monotonic):
        self._segundos = segundos  # 0 apaga el modo
        self._reloj = reloj
        self._vence: dict[Clave, float] = {}
        self._cerrada: dict[Clave, float] = {}

    def ahora(self) -> float:
        return self._reloj()

    def abierta(self, clave: Clave) -> bool:
        return self._vence.get(clave, 0) > self._reloj()

    def abrir(self, clave: Clave, recibido: float) -> None:
        """Argo respondió un mensaje recibido en ese momento.

        Si la persona se despidió mientras Argo contestaba, no se reabre.
        """
        if self._segundos > 0 and recibido > self._cerrada.get(clave, float("-inf")):
            self._vence[clave] = self._reloj() + self._segundos

    def renovar(self, clave: Clave) -> None:
        self._vence[clave] = self._reloj() + self._segundos

    def cerrar(self, clave: Clave) -> None:
        self._vence.pop(clave, None)
        self._cerrada[clave] = self._reloj()
