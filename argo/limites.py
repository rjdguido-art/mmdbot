"""Calcula cuánto hay que esperar para usar un modelo sin pasarse de su cuota."""

import math
import time

from .config import Modelo
from .uso import DIA, Uso


def _espera_ventana(eventos, ahora, ventana, max_solicitudes, max_tokens, tokens) -> float:
    """Segundos hasta que la ventana móvil tenga lugar para una solicitud más."""
    if tokens > max_tokens or max_solicitudes < 1:
        return math.inf
    cantidad, gastados = len(eventos), sum(t for _, t in eventos)
    espera = 0.0
    for fecha, t in eventos:
        if cantidad < max_solicitudes and gastados + tokens <= max_tokens:
            break
        cantidad -= 1
        gastados -= t
        espera = fecha + ventana - ahora
    return max(0.0, espera)


class Limites:
    def __init__(self, uso: Uso, reloj=time.time):
        self._uso = uso
        self._reloj = reloj
        self._bloqueado_hasta: dict[str, float] = {}

    def espera(self, m: Modelo, tokens: int) -> float:
        ahora = self._reloj()
        return max(
            self._bloqueado_hasta.get(m.nombre, 0) - ahora,
            _espera_ventana(
                self._uso.eventos(m.nombre, 60), ahora, 60, m.por_minuto, m.tokens_minuto, tokens
            ),
            _espera_ventana(
                self._uso.eventos(m.nombre, DIA), ahora, DIA, m.por_dia, m.tokens_dia, tokens
            ),
            0.0,
        )

    def bloquear(self, m: Modelo, segundos: float) -> None:
        """El proveedor respondió 429: no usar este modelo por un rato."""
        self._bloqueado_hasta[m.nombre] = self._reloj() + max(1.0, segundos)
