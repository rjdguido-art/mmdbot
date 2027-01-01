"""Límite de mensajes por persona. Solo guarda IDs y horas, en memoria."""

import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

from .uso import DIA


@dataclass
class _Persona:
    aceptados: deque = field(default_factory=deque)
    avisada: bool = False


class LimitePersonas:
    def __init__(self, segundos: float, por_dia: int, reloj=time.monotonic):
        self._segundos = segundos
        self._por_dia = por_dia
        self._reloj = reloj
        self._personas: dict[int, _Persona] = defaultdict(_Persona)

    def revisar(self, persona_id: int) -> tuple[float, bool]:
        """(segundos que faltan, si toca avisar). Con 0 segundos, el mensaje cuenta.

        Avisa una sola vez; el aviso se rearma cuando se acepta otro mensaje.
        """
        ahora = self._reloj()
        p = self._personas[persona_id]
        while p.aceptados and p.aceptados[0] <= ahora - DIA:
            p.aceptados.popleft()

        espera = 0.0
        if p.aceptados:
            espera = p.aceptados[-1] + self._segundos - ahora
            if len(p.aceptados) >= self._por_dia:
                espera = max(espera, p.aceptados[0] + DIA - ahora)
        if espera > 0:
            avisar, p.avisada = not p.avisada, True
            return espera, avisar
        p.aceptados.append(ahora)
        p.avisada = False
        return 0.0, False
