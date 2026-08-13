"""Helper condivisi: hashing, slug, titoli, formattazione tempo."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

# Caratteri che rompono i wikilink di Obsidian o i filesystem.
UNSAFE_TITLE_CHARS = re.compile(r'[\\/:*?"<>|\[\]#^]+')
MULTISPACE = re.compile(r"\s+")


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            h.update(block)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def slugify(text: str, max_len: int = 60) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    text = re.sub(r"[\s_-]+", "-", text)
    return text[:max_len].strip("-") or "documento"


def safe_title(text: str, max_len: int = 90) -> str:
    """Titolo utilizzabile sia come filename sia come target di wikilink."""
    text = UNSAFE_TITLE_CHARS.sub(" ", text)
    text = MULTISPACE.sub(" ", text).strip(" .-")
    if len(text) > max_len:
        text = text[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return text or "Senza titolo"


def humanize_filename(path: Path) -> str:
    """Nome file -> titolo leggibile, togliendo separatori e ID Zettel gia' presenti."""
    stem = re.sub(r"^\d{8,14}[ _-]*", "", path.stem)
    stem = re.sub(r"[_\-]+", " ", stem)
    stem = MULTISPACE.sub(" ", stem).strip()
    return safe_title(stem.capitalize() if stem.islower() else stem)


def fmt_timestamp(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def leading_h1(markdown: str) -> str | None:
    """H1 in prima riga utile: quello e' un titolo. Un heading piu' in basso, o di
    livello inferiore, e' un titolo di sezione: prenderlo produce note intitolate
    "Capitolo 1" o "Testo riconosciuto"."""
    for line in markdown.splitlines():
        if not line.strip():
            continue
        m = re.match(r"^#\s+(.+?)\s*#*$", line)
        return m.group(1).strip() if m else None
    return None


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " […]"
