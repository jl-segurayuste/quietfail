"""Texto de ficheros ajenos (nombres, rutas, mensajes) antes de sacarlo por la terminal."""

from __future__ import annotations

import unicodedata


def printable(text: str) -> str:
    """Escapa los caracteres de control y de formato (`\\x1b`, `\\u202e`, saltos de línea…).

    Un nombre de fichero puede llevar secuencias que borran líneas de la terminal: bastaba para
    que un hallazgo desapareciera del informe."""
    return "".join(
        c.encode("unicode_escape").decode("ascii") if unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp")
        else c
        for c in text
    )
