"""Contratto comune dei converter e contesto di conversione."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..assets import Asset
from ..config import Settings
from ..llm import LLM

IT_STOPWORDS = {"il", "lo", "la", "che", "di", "un", "una", "per", "con", "non", "del", "della",
                "sono", "come", "anche", "piu", "questo", "nella", "alla", "dei", "delle", "e"}
EN_STOPWORDS = {"the", "of", "and", "to", "in", "that", "is", "for", "with", "as", "on", "are",
                "this", "be", "by", "from", "it", "or", "an", "which"}


def detect_lang(text: str) -> str:
    words = re.findall(r"[a-zàèéìòù]+", text.lower())[:1500]
    if not words:
        return "it"
    it = sum(w in IT_STOPWORDS for w in words)
    en = sum(w in EN_STOPWORDS for w in words)
    return "en" if en > it else "it"


LANG_NAME = {"it": "italiano", "en": "inglese"}


@dataclass
class ConvertResult:
    """Output grezzo di un converter, prima della normalizzazione per l'ingestion."""

    markdown: str
    engine: str
    assets: list[Asset] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def lang(self) -> str:
        return self.meta.get("lang") or detect_lang(self.markdown)

    def warn(self, message: str) -> None:
        self.warnings.append(message)


@dataclass
class Context:
    """Tutto cio' che un converter puo' toccare oltre al file sorgente."""

    settings: Settings
    llm: LLM
    doc_dir: Path  # cartella di output fedele del documento (assets/ ci sta dentro)
    verbose: bool = False

    @property
    def use_llm(self) -> bool:
        return self.llm.usable


class ConversionError(RuntimeError):
    """Il motore non e' riuscito a produrre nulla di utile: il router prova il successivo."""
