"""Registro de solicitudes y tokens gastados. No guarda ningún mensaje."""

import sqlite3
import time
from pathlib import Path

DIA = 86400


class Uso:
    def __init__(self, ruta: str | Path, reloj=time.time):
        if str(ruta) != ":memory:":
            Path(ruta).parent.mkdir(parents=True, exist_ok=True)
        self._reloj = reloj
        self._db = sqlite3.connect(ruta)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS uso (fecha REAL NOT NULL, modelo TEXT NOT NULL, tokens INTEGER NOT NULL)"
        )
        self._db.execute("CREATE INDEX IF NOT EXISTS uso_modelo_fecha ON uso (modelo, fecha)")
        self._db.commit()

    def registrar(self, modelo: str, tokens: int) -> None:
        ahora = self._reloj()
        with self._db:
            self._db.execute("INSERT INTO uso VALUES (?, ?, ?)", (ahora, modelo, tokens))
            self._db.execute("DELETE FROM uso WHERE fecha < ?", (ahora - 7 * DIA,))

    def eventos(self, modelo: str, segundos: float) -> list[tuple[float, int]]:
        """(fecha, tokens) de la ventana pedida, del más viejo al más nuevo."""
        return self._db.execute(
            "SELECT fecha, tokens FROM uso WHERE modelo = ? AND fecha > ? ORDER BY fecha",
            (modelo, self._reloj() - segundos),
        ).fetchall()

    def total_dia(self, modelo: str) -> tuple[int, int]:
        eventos = self.eventos(modelo, DIA)
        return len(eventos), sum(t for _, t in eventos)

    def ultimo_modelo(self) -> str | None:
        fila = self._db.execute(
            "SELECT modelo FROM uso WHERE tokens > 0 ORDER BY fecha DESC LIMIT 1"
        ).fetchone()
        return fila[0] if fila else None

    def cerrar(self) -> None:
        self._db.close()
