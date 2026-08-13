"""Immagini estratte: salvataggio, filtro di significativita', descrizione VLM.

Il filtro conta: senza, l'output LLM-ready si riempie di descrizioni di loghi e
righelli grafici, che sono rumore puro per la ricerca semantica.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .llm import LLM
from .util import sha256_bytes

log = logging.getLogger(__name__)

DESCRIBE_PROMPT = """Descrivi questa immagine estratta da un documento, per un indice di ricerca semantica.

Regole:
- Scrivi in {lang}. Da 1 a 4 frasi, niente preamboli tipo "L'immagine mostra".
- Se e' un grafico o una tabella: riporta cosa misura, gli assi, l'andamento e i valori chiave.
- Se e' uno schema o un diagramma: elenca gli elementi e le relazioni fra loro.
- Se contiene testo leggibile e rilevante, trascrivilo.
- Se e' puramente decorativa (logo, sfondo, icona, foto d'archivio senza informazione),
  rispondi esattamente con: DECORATIVA

Contesto del documento: {context}"""


@dataclass
class Asset:
    """Un'immagine estratta. `rel_path` e' relativo alla cartella del documento."""

    rel_path: str
    data: bytes = field(repr=False, default=b"")
    width: int = 0
    height: int = 0
    page: int | None = None
    caption: str | None = None
    description: str | None = None
    significant: bool = True
    # L'immagine E' il documento (converter `image`): il suo contenuto sta gia' nel
    # corpo della nota, quindi non va ne' ridescritta ne' resa una seconda volta.
    is_source: bool = False
    digest: str = ""

    def __post_init__(self) -> None:
        if self.data and not self.digest:
            self.digest = sha256_bytes(self.data)

    @property
    def name(self) -> str:
        return Path(self.rel_path).name


def filter_significant(
    assets: list[Asset], cfg: dict, page_count: int = 1, page_area: float | None = None
) -> list[Asset]:
    """Marca come non significative le immagini piccole e quelle ricorrenti (loghi)."""
    min_side = cfg.get("min_side_px", 180)
    min_ratio = cfg.get("min_area_ratio", 0.03)
    repeat_ratio = cfg.get("repeat_ratio_decorative", 0.3)

    repeats = Counter(a.digest for a in assets if a.digest)
    repeat_threshold = max(2, int(page_count * repeat_ratio)) if page_count > 2 else 10**6

    for a in assets:
        reasons = []
        if min(a.width, a.height) < min_side:
            reasons.append("troppo piccola")
        if page_area and a.width * a.height < page_area * min_ratio:
            reasons.append("area trascurabile")
        if repeats.get(a.digest, 0) >= repeat_threshold:
            reasons.append("ricorrente su piu' pagine")
        if reasons:
            a.significant = False
            log.debug("immagine scartata %s: %s", a.rel_path, ", ".join(reasons))
    return assets


def dedupe(assets: list[Asset]) -> list[Asset]:
    """Un'immagine identica ripetuta va salvata una volta sola."""
    seen: dict[str, Asset] = {}
    out = []
    for a in assets:
        if a.digest and a.digest in seen:
            a.rel_path = seen[a.digest].rel_path
            a.data = b""
            continue
        if a.digest:
            seen[a.digest] = a
        out.append(a)
    return out


def save_all(assets: list[Asset], doc_dir: Path) -> None:
    for a in assets:
        if not a.data:
            continue
        target = doc_dir / a.rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(a.data)


def describe_all(assets: list[Asset], llm: LLM, cfg: dict, *, context: str, lang: str = "italiano") -> int:
    """Descrive le immagini significative. Ritorna quante ne ha descritte."""
    if not (cfg.get("describe", True) and llm.usable):
        return 0
    budget = cfg.get("max_described_per_doc", 40)
    described = 0
    prompt = DESCRIBE_PROMPT.format(lang=lang, context=context)

    for a in assets:
        if not a.significant or a.is_source or not a.data or described >= budget:
            continue
        answer = llm.vision(prompt, [a.data])
        if not answer:
            continue
        answer = answer.strip()
        if answer.upper().startswith("DECORATIVA"):
            a.significant = False  # il modello ha visto quello che l'euristica non poteva vedere
            continue
        a.description = answer
        described += 1

    if described >= budget:
        log.warning("raggiunto il tetto di %d immagini descritte per documento", budget)
    return described
