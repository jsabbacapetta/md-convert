"""Immagini singole: foto di lavagne, slide fotografate, screenshot, scansioni.

OCR locale per il testo letterale piu' descrizione VLM per il contenuto visivo:
sono informazioni diverse e vale la pena tenerle entrambe, separate.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from .. import macvision
from ..assets import Asset
from .base import LANG_NAME, ConversionError, Context, ConvertResult, detect_lang

log = logging.getLogger(__name__)

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".heic", ".heif", ".tif", ".tiff", ".gif", ".bmp", ".webp"}

DESCRIBE_PROMPT = """Analizza questa immagine e rendila in Markdown per un archivio di conoscenza.

Regole:
- Scrivi in {lang}.
- Se contiene testo (lavagna, slide, documento, screenshot), trascrivilo per intero
  rispettando la struttura: titoli, elenchi, tabelle.
- Se contiene uno schema o un grafico, descrivi elementi, relazioni e valori chiave.
- Niente preamboli e niente commenti sullo stile.
- Non racchiudere la risposta in un blocco di codice."""


def _mostly_contained(ocr_text: str, description: str, threshold: float = 0.7) -> bool:
    """Il VLM di solito trascrive gia' il testo che vede: ripeterlo con l'OCR
    raddoppia lo stesso contenuto negli embedding senza aggiungere nulla."""
    if not description:
        return False
    words = [w for w in re.findall(r"\w+", ocr_text.lower()) if len(w) > 2]
    if not words:
        return True
    seen = set(re.findall(r"\w+", description.lower()))
    return sum(w in seen for w in words) / len(words) >= threshold


def convert(path: Path, ctx: Context) -> ConvertResult:
    ocr_text = ""
    if macvision.available():
        try:
            ocr_text = macvision.ocr(path, ctx.settings.ocr.get("languages")).text.strip()
        except Exception as e:
            log.warning("OCR fallito su %s: %s", path.name, e)

    description = ""
    if ctx.use_llm and ctx.settings.images.get("describe", True):
        lang = LANG_NAME.get(detect_lang(ocr_text) if ocr_text else "it", "italiano")
        description = (ctx.llm.vision(DESCRIBE_PROMPT.format(lang=lang), [path]) or "").strip()

    if not ocr_text and not description:
        raise ConversionError("nessun testo riconosciuto e nessuna descrizione disponibile")

    data = path.read_bytes()
    from .office import _image_size

    w, h = _image_size(data)
    asset = Asset(rel_path=f"assets/{path.name}", data=data, width=w, height=h,
                  description=description or None, is_source=True)

    parts = []
    if description:
        parts.append(description)
    if ocr_text and not _mostly_contained(ocr_text, description):
        parts.append("## Testo riconosciuto\n\n" + ocr_text)
    parts.append(f"![]({asset.rel_path})")

    result = ConvertResult(markdown="\n\n".join(parts), engine="vision-ocr+vlm" if description else "vision-ocr",
                           assets=[asset])
    result.meta.update(doc_type="immagine", width=w, height=h)
    return result
