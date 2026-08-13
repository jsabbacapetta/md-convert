"""Metadati inferiti: titolo, abstract, tag e topic.

I topic diventano wikilink nel frontmatter, quindi archi nel grafo Neo4j: per non
riempirlo di nodi quasi-duplicati, ogni topic generato viene agganciato alla nota
esistente piu' simile quando la somiglianza supera enrich.topic_match_cutoff.
"""

from __future__ import annotations

import difflib
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .llm import LLM
from .util import safe_title, truncate

log = logging.getLogger(__name__)

MAX_INPUT_CHARS = 14000
ZETTEL_PREFIX = re.compile(r"^\d{12}[ _]?")

SYSTEM = "Sei un archivista che cataloga documenti per una knowledge base personale. Rispondi solo con JSON valido."

PROMPT = """Analizza il documento e restituisci un oggetto JSON con esattamente queste chiavi:

{{
  "title": "titolo del documento, conciso e informativo, nella lingua del documento",
  "abstract": "3-5 righe che dicono di cosa tratta, quali tesi sostiene e a cosa serve. Nessun preambolo.",
  "tags": ["3-{max_tags} tag minuscoli, singola parola o parole-unite-da-trattino, nessun #"],
  "topics": ["fino a {max_topics} concetti chiave, come nomi propri di concetto in maiuscolo iniziale"],
  "doc_lang": "it oppure en",
  "doc_date": "data del documento in formato YYYY-MM-DD, oppure null se non e' esplicita nel testo",
  "author": "autore o organizzazione, oppure null"
}}

Regole:
- Scrivi title, abstract e topics nella lingua del documento.
- I topics sono temi trasversali riutilizzabili ("Apprendimento esperienziale", "Retrieval aumentato"),
  non sintagmi specifici del singolo documento.
- Se esiste gia' un topic con lo stesso significato in questa lista, riusa la formulazione esatta:
{known_topics}
- Non inventare: se un dato non e' nel documento, usa null.

Nome del file: {filename}

Documento:
---
{content}
---"""


@dataclass
class Enrichment:
    title: str | None = None
    abstract: str | None = None
    tags: list[str] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    lang: str | None = None
    date: str | None = None
    author: str | None = None


@lru_cache(maxsize=4)
def vault_note_titles(vault_path: Path) -> tuple[str, ...]:
    """Titoli delle note esistenti, per agganciare i topic a nodi gia' nel grafo."""
    if not vault_path.is_dir():
        return ()
    titles = set()
    for md in vault_path.rglob("*.md"):
        if any(part.startswith(".") for part in md.parts):
            continue
        titles.add(ZETTEL_PREFIX.sub("", md.stem).strip())
    return tuple(sorted(t for t in titles if t))


def _snap_topics(topics: list[str], known: tuple[str, ...], cutoff: float) -> list[str]:
    snapped = []
    for topic in topics:
        topic = safe_title(topic.strip(), max_len=60)
        if not topic:
            continue
        matches = difflib.get_close_matches(topic, known, n=1, cutoff=cutoff)
        if matches:
            log.debug("topic '%s' agganciato alla nota esistente '%s'", topic, matches[0])
            topic = matches[0]
        if topic not in snapped:
            snapped.append(topic)
    return snapped


def _normalize_tags(raw: list) -> list[str]:
    tags = []
    for tag in raw:
        tag = re.sub(r"[^\w\-/]", "-", str(tag).strip().lstrip("#").lower()).strip("-")
        tag = re.sub(r"-{2,}", "-", tag)
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def enrich(markdown: str, filename: str, llm: LLM, cfg: dict, vault_path: Path) -> Enrichment:
    if not llm.usable:
        return Enrichment()

    known = vault_note_titles(vault_path) if cfg.get("topics", True) else ()
    known_sample = "\n".join(f"  - {t}" for t in known[:400]) or "  (nessuna)"

    payload = llm.json(
        PROMPT.format(
            max_tags=cfg.get("max_tags", 6),
            max_topics=cfg.get("max_topics", 5),
            known_topics=known_sample,
            filename=filename,
            content=truncate(markdown, MAX_INPUT_CHARS),
        ),
        system=SYSTEM,
    )
    if not payload:
        return Enrichment()

    date = payload.get("doc_date")
    if date and not re.match(r"^\d{4}-\d{2}-\d{2}$", str(date)):
        date = None

    return Enrichment(
        title=safe_title(str(payload["title"])) if payload.get("title") else None,
        abstract=str(payload["abstract"]).strip() if cfg.get("abstract", True) and payload.get("abstract") else None,
        tags=_normalize_tags(payload.get("tags") or []) if cfg.get("tags", True) else [],
        topics=_snap_topics(payload.get("topics") or [], known, cfg.get("topic_match_cutoff", 0.85))
        if cfg.get("topics", True) else [],
        lang=payload.get("doc_lang") if payload.get("doc_lang") in ("it", "en") else None,
        date=date,
        author=str(payload["author"]).strip() if payload.get("author") else None,
    )
