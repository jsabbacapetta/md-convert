"""Normalizzazione markdown per l'ingestion.

Il chunker di kb-pipeline splitta su H1-H3, unisce fino a target_chars e sopra
max_chars taglia a caratteri. Quel taglio cieco distrugge tabelle e paragrafi
lunghi: qui li spezziamo prima, in punti sensati.
"""

from __future__ import annotations

import html
import re
from collections import Counter

from .assets import Asset

IMAGE_RE = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)(?:\s+\"[^\"]*\")?\)")
HTML_IMG_RE = re.compile(r"<img[^>]*>", re.IGNORECASE)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*$", re.MULTILINE)
TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
SENTENCE_END_RE = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÀ-Ü“\"«])")


def strip_leading_title(text: str, title: str) -> str:
    """Toglie la prima riga se ripete il titolo gia' presente nell'heading.

    Serve sia al testo estratto dalla slide sia alla resa del VLM, che quasi sempre
    riapre con il titolo: lasciarlo raddoppia le stesse parole dentro il chunk.
    """
    def _key(s: str) -> str:
        return re.sub(r"[^\w]+", "", s.lstrip("#* ").lower())

    target = _key(title)
    if not target:
        return text.strip()
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        return "\n".join(lines[i + 1:]).strip() if _key(line) == target else text.strip()
    return text.strip()


HARD_WRAP_STOP = ("#", "-", "*", ">", "|", "`", "1.", "2.", "3.", "4.", "5.", "6.", "7.", "8.", "9.")


def rewrap(text: str) -> str:
    """Ricompone i ritorni a capo tipografici in paragrafi.

    L'OCR restituisce una riga per riga stampata: lasciarle spezzate frammenta le
    frasi e peggiora gli embedding. Si uniscono le righe che continuano la frase,
    lasciando intatti heading, elenchi e tabelle.
    """
    out: list[str] = []
    for block in text.split("\n\n"):
        merged: list[str] = []
        for line in block.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            previous = merged[-1].rstrip() if merged else ""
            structural = stripped.startswith(HARD_WRAP_STOP) or previous.startswith(("#", "|"))
            hyphenated = previous.endswith("-")
            unfinished = not previous.endswith((".", "?", "!", ":", ";", '"', "»"))
            if merged and not structural and (hyphenated or (unfinished and not stripped[:1].isupper())
                                              or previous.endswith(",")):
                merged[-1] = (previous[:-1] + stripped) if hyphenated else f"{previous} {stripped}"
            else:
                merged.append(stripped)
        out.append("\n".join(merged))
    return "\n\n".join(b for b in out if b.strip())


def unescape_entities(md: str) -> str:
    """docling e pandoc lasciano entita' HTML (&gt;, &amp;, &nbsp;) nel testo: nel
    markdown sono rumore e negli embedding lo sono ancora di piu'. I blocchi di
    codice restano intatti, li' l'entita' puo' essere il contenuto."""
    pieces = re.split(r"(```.*?```|`[^`\n]+`)", md, flags=re.DOTALL)
    return "".join(p if i % 2 else html.unescape(p).replace("\xa0", " ") for i, p in enumerate(pieces))


def collapse_blanks(md: str) -> str:
    md = re.sub(r"[ \t]+$", "", md, flags=re.MULTILINE)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip() + "\n"


def _looks_like_prose(line: str) -> bool:
    """Una riga lunga che chiude una frase e' testo, non un pie' di pagina.
    Serve a non cannibalizzare il corpo di documenti molto ripetitivi (moduli,
    contratti, schede) dove una frase puo' ripetersi identica su ogni pagina."""
    return len(line) > 40 and line.rstrip().endswith((".", "?", "!", ";", ":"))


def strip_repeated_lines(pages: list[str], min_pages: int = 4, ratio: float = 0.6) -> list[str]:
    """Rimuove intestazioni e pie' di pagina: righe identiche su gran parte delle pagine."""
    if len(pages) < min_pages:
        return pages
    counts: Counter[str] = Counter()
    for page in pages:
        lines = [l.strip() for l in page.strip().splitlines() if l.strip()]
        for line in set(lines[:2] + lines[-2:]):
            counts[line] += 1
    threshold = max(2, int(len(pages) * ratio))
    boilerplate = {
        line for line, n in counts.items()
        if n >= threshold and len(line) < 120 and not line.startswith(("#", "|"))
        and not _looks_like_prose(line)
    }
    if not boilerplate:
        return pages
    return [
        "\n".join(l for l in page.splitlines() if l.strip() not in boilerplate)
        for page in pages
    ]


def strip_page_numbers(md: str) -> str:
    return re.sub(r"^\s*(?:pag(?:ina)?\.?\s*)?\d{1,4}\s*(?:/\s*\d{1,4})?\s*$", "", md,
                  flags=re.MULTILINE | re.IGNORECASE)


def normalize_headings(md: str, title: str) -> str:
    """Un solo H1 (il titolo), nessun salto di livello, niente heading vuoti.

    Serve al chunker: i breadcrumb si costruiscono su H1-H3, quindi una gerarchia
    sballata produce chunk senza contesto.
    """
    def _parse(line: str) -> tuple[int, str] | None:
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*$", line)
        return (len(m.group(1)), m.group(2).strip()) if m else None

    def _is_title(text: str) -> bool:
        return text.lower() == title.strip().lower()

    # Il titolo viene riemesso dal renderer: il suo livello non deve entrare nel
    # rimappaggio, o le sezioni di primo livello scivolano tutte di un gradino.
    kept = [lvl for line in md.splitlines()
            if (h := _parse(line)) and h[1] and not _is_title(h[1]) for lvl in (h[0],)]
    if not kept:
        return md
    remap = {lvl: min(6, i + 2) for i, lvl in enumerate(sorted(set(kept)))}

    out = []
    for line in md.splitlines():
        heading = _parse(line)
        if heading is None:
            out.append(line)
            continue
        level, text = heading
        if not text or _is_title(text):
            continue
        out.append(f"{'#' * remap[level]} {text}")
    return "\n".join(out)


def _table_blocks(md: str) -> list[tuple[int, int]]:
    lines = md.splitlines()
    blocks, start = [], None
    for i, line in enumerate(lines):
        if TABLE_ROW_RE.match(line):
            start = i if start is None else start
        elif start is not None:
            blocks.append((start, i))
            start = None
    if start is not None:
        blocks.append((start, len(lines)))
    return blocks


def split_long_tables(md: str, max_chars: int) -> str:
    """Spezza le tabelle oltre max_chars ripetendo l'header in ogni parte."""
    lines = md.splitlines()
    for start, end in reversed(_table_blocks(md)):
        block = lines[start:end]
        if len("\n".join(block)) <= max_chars or len(block) < 4:
            continue
        header, sep, body = block[0], block[1], block[2:]
        head_len = len(header) + len(sep) + 2
        parts, current = [], []
        for row in body:
            if current and head_len + sum(len(r) + 1 for r in current) + len(row) > max_chars:
                parts.append(current)
                current = []
            current.append(row)
        if current:
            parts.append(current)

        rendered = []
        for n, part in enumerate(parts, 1):
            rendered.append(f"*Tabella — parte {n} di {len(parts)}*")
            rendered.append(header)
            rendered.append(sep)
            rendered.extend(part)
            rendered.append("")
        lines[start:end] = rendered
    return "\n".join(lines)


def split_long_paragraphs(md: str, max_chars: int) -> str:
    """Un paragrafo unico oltre max_chars verrebbe tagliato a meta' di una frase."""
    out = []
    for block in md.split("\n\n"):
        if len(block) <= max_chars or block.lstrip().startswith(("|", "```", ">", "#", "-", "*")):
            out.append(block)
            continue
        sentences = SENTENCE_END_RE.split(block)
        current = ""
        for sentence in sentences:
            if current and len(current) + len(sentence) + 1 > max_chars:
                out.append(current.strip())
                current = sentence
            else:
                current = f"{current} {sentence}".strip()
        if current:
            out.append(current.strip())
    return "\n\n".join(out)


def replace_images(md: str, assets: list[Asset]) -> str:
    """Sostituisce i riferimenti immagine con la descrizione testuale.

    Nel vault non usiamo ne' ![]() ne' ![[embed]]: la pipeline trasforma gli embed
    in "(embed: x)" e un link a un file fuori dal vault non sarebbe comunque
    risolvibile. La descrizione, invece, e' contenuto ricercabile.
    """
    by_name = {a.name: a for a in assets}

    def _sub(m: re.Match) -> str:
        asset = by_name.get(m.group("src").split("/")[-1])
        if asset is None:
            alt = (m.group("alt") or "").strip()
            return f"> **Immagine:** {alt}" if alt else ""
        if not asset.significant or asset.is_source:
            return ""
        pieces = []
        if asset.caption:
            pieces.append(f"**{asset.caption.strip()}**")
        text = asset.description or (m.group("alt") or "").strip()
        if not text:
            # niente descrizione (LLM disattivo o fallito): meglio un puntatore
            # tracciabile all'output fedele che una riga vuota di contenuto
            return f"> *(figura non descritta: {asset.name})*"
        pieces.append(text)
        return "> **Immagine.** " + " — ".join(pieces)

    md = IMAGE_RE.sub(_sub, md)
    md = HTML_IMG_RE.sub("", md)
    return md


def orphan_descriptions(md: str, assets: list[Asset]) -> str:
    """Descrizioni di immagini significative che non hanno un riferimento nel testo."""
    referenced = {m.group("src").split("/")[-1] for m in IMAGE_RE.finditer(md)}
    orphans = [a for a in assets if a.significant and a.description and a.name not in referenced]
    if not orphans:
        return ""
    lines = ["## Immagini del documento", ""]
    for a in orphans:
        label = f"Pagina {a.page}" if a.page else a.name
        lines.append(f"- **{label}.** {a.description}")
    return "\n".join(lines) + "\n"


def for_ingestion(md: str, title: str, assets: list[Asset], cfg: dict) -> str:
    """Pipeline completa fedele -> LLM-ready."""
    max_chars = cfg.get("max_chars", 2400)
    md = unescape_entities(md)
    md = replace_images(md, assets)
    md = strip_page_numbers(md)
    md = normalize_headings(md, title)
    md = split_long_tables(md, max_chars)
    md = split_long_paragraphs(md, max_chars)
    return collapse_blanks(md)
