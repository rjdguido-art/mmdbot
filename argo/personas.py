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

    def espera_corta(self, persona_id: int) -> float:
        """Segundos que faltan para cumplir la pausa entre mensajes."""
        aceptados = self._personas[persona_id].aceptados
        return max(0.0, aceptados[-1] + self._segundos - self._reloj()) if aceptados else 0.0

    def espera_dia(self, persona_id: int) -> float:
        """Segundos que faltan si ya gastó sus mensajes del día."""
        ahora = self._reloj()
        aceptados = self._personas[persona_id].aceptados
        while aceptados and aceptados[0] <= ahora - DIA:
            aceptados.popleft()
        return aceptados[0] + DIA - ahora if len(aceptados) >= self._por_dia else 0.0

    def revisar(self, persona_id: int) -> tuple[float, bool]:
        """(segundos que faltan, si toca avisar). Con 0 segundos, el mensaje cuenta.

        Avisa una sola vez; el aviso se rearma cuando se acepta otro mensaje.
        """
        p = self._personas[persona_id]
        espera = max(self.espera_corta(persona_id), self.espera_dia(persona_id))
        if espera > 0:
            avisar, p.avisada = not p.avisada, True
            return espera, avisar
        p.aceptados.append(self._reloj())
        p.avisada = False
        return 0.0, False
