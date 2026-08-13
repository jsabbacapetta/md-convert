"""Scrittura della nota LLM-ready nel vault Obsidian.

Il frontmatter e' reso a mano, non con yaml.dump, per due ragioni:
- kb-pipeline estrae i wikilink dal frontmatter riga per riga, quindi `topics`
  deve stare su una riga sola in stile flow;
- le chiavi vanno emesse nell'ordine canonico che la pipeline si aspetta, con le
  chiavi non canoniche (tecniche) in coda, dove finiscono in `extra`.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

# Ordine di emissione: prima le chiavi canoniche di kb_pipeline.normalize.
CANONICAL_ORDER = [
    "title", "date", "created", "type", "author", "source", "url",
    "tags", "topics", "categories", "client", "project",
]
NEEDS_QUOTES = re.compile(r'^[\s>|\-?:,\[\]{}#&*!%@`]|[:#]\s|^$|^(?:true|false|null|yes|no|on|off)$|^[\d.]+$', re.IGNORECASE)


def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if NEEDS_QUOTES.search(text) or '"' in text:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def _flow_list(values: list[str], *, wikilink: bool = False) -> str:
    items = [f'"[[{v}]]"' if wikilink else _scalar(v) for v in values]
    return "[" + ", ".join(items) + "]"


def render_frontmatter(meta: dict[str, Any], wikilink_keys: tuple[str, ...] = ("topics",)) -> str:
    lines = ["---"]
    ordered = [k for k in CANONICAL_ORDER if k in meta] + [k for k in meta if k not in CANONICAL_ORDER]
    for key in ordered:
        value = meta[key]
        if value is None or value == [] or value == "":
            continue
        if isinstance(value, list):
            lines.append(f"{key}: {_flow_list([str(v) for v in value], wikilink=key in wikilink_keys)}")
        else:
            lines.append(f"{key}: {_scalar(value)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def allocate_path(folder: Path, title: str, when: datetime | None = None) -> Path:
    """`202608131430 Titolo.md`: il prefisso a 12 cifre e' l'ID Zettel che il
    parser della kb-pipeline riconosce. In caso di collisione si scala di un minuto."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = when or datetime.now()
    for _ in range(600):
        candidate = folder / f"{stamp.strftime('%Y%m%d%H%M')} {title}.md"
        if not candidate.exists():
            return candidate
        stamp = stamp.replace(second=0, microsecond=0)
        stamp = stamp.fromtimestamp(stamp.timestamp() + 60)
    raise RuntimeError("impossibile allocare un ID Zettel libero")


def build_note(*, title: str, meta: dict[str, Any], abstract: str | None, body: str,
               warnings: list[str]) -> str:
    parts = [render_frontmatter(meta), f"\n# {title}\n"]
    if abstract:
        parts.append(f"\n{abstract.strip()}\n")
    parts.append(f"\n{body.strip()}\n")
    if warnings:
        notes = "\n".join(f"> - {w}" for w in warnings)
        parts.append(f"\n> [!warning] Note di conversione\n{notes}\n")
    return "".join(parts)


def write_note(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path
