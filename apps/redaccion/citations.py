"""Generador de referencias APA 7 en español (reglas fijas, sin modelo de lenguaje)."""

from __future__ import annotations

import re

CITATION_KINDS = [
    ("web", "Página web"),
    ("libro", "Libro"),
    ("articulo", "Artículo de revista"),
    ("tesis", "Tesis"),
]

MESES = {
    "01": "enero", "02": "febrero", "03": "marzo", "04": "abril", "05": "mayo", "06": "junio",
    "07": "julio", "08": "agosto", "09": "setiembre", "10": "octubre", "11": "noviembre", "12": "diciembre",
}


def _authors(raw: str) -> list[str]:
    return [line.strip() for line in re.split(r"[;\n]+", raw or "") if line.strip()]


def _apa_name(name: str) -> str:
    """«Pérez Gómez, Ana María» -> «Pérez Gómez, A. M.»; sin coma se deja igual."""
    if "," not in name:
        return name
    surname, given = (part.strip() for part in name.split(",", 1))
    initials = " ".join(f"{word[0].upper()}." for word in re.split(r"[\s-]+", given) if word)
    return f"{surname}, {initials}".strip().rstrip(",")


def _join(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} y {names[1]}"
    return ", ".join(names[:-1]) + ", y " + names[-1]


def _date(year: str) -> str:
    return year if year else "s. f."


def _end(text: str) -> str:
    return text if text.endswith((".", "?", "!")) else text + "."


def build_apa_reference(data: dict) -> dict | None:
    """
    Devuelve {"parts": [(texto, cursiva)], "text", "in_text"} o None si falta el título.
    Se arma con lo que el estudiante escribió: no se inventa ningún dato.
    """
    title = (data.get("title") or "").strip()
    if not title:
        return None
    kind = data.get("kind") or "web"
    names = [_apa_name(name) for name in _authors(data.get("authors", ""))]
    year = (data.get("year") or "").strip()
    container = (data.get("container") or "").strip()
    publisher = (data.get("publisher") or "").strip()
    url = (data.get("url") or "").strip()

    parts: list[tuple[str, bool]] = []
    if names:
        parts.append((_end(_join(names)) + " ", False))
    parts.append((f"({_date(year)}). ", False))

    if kind == "libro":
        parts.append((_end(title), True))
        if publisher:
            parts.append((f" {_end(publisher)}", False))
    elif kind == "articulo":
        parts.append((f"{_end(title)} ", False))
        if container:
            parts.append((_end(container), True))
    elif kind == "tesis":
        parts.append((title, True))
        parts.append((" [Tesis]. ", False))
        if publisher:
            parts.append((_end(publisher), False))
    else:
        parts.append((_end(title), True))
        if container:
            parts.append((f" {_end(container)}", False))
    if url:
        parts.append((f" {url}", False))

    surnames = [name.split(",")[0].strip() for name in names]
    if not surnames:
        who = title[:40]
    elif len(surnames) == 1:
        who = surnames[0]
    elif len(surnames) == 2:
        who = f"{surnames[0]} y {surnames[1]}"
    else:
        who = f"{surnames[0]} et al."
    return {
        "parts": parts,
        "text": "".join(text for text, _ in parts),
        "in_text": f"({who}, {_date(year)})",
    }
