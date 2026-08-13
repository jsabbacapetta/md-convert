"""Instradamento sorgente -> motore, con catena di fallback.

Ogni tipo ha una lista ordinata di candidati: il primo che non solleva
ConversionError vince. Cosi' un docling rotto o un pandoc mancante degradano
verso un motore piu' povero invece di far fallire la conversione.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from .converters import ConversionError, Context, ConvertResult
from .converters import image as image_conv
from .converters import mail, media, office, plain, web
from .converters import pdf as pdf_conv

log = logging.getLogger(__name__)

Converter = Callable[[Path, Context], ConvertResult]

ROUTES: dict[str, list[Converter]] = {
    ".pdf": [pdf_conv.convert],
    ".pptx": [office.convert_pptx, office.convert_pandoc],
    ".ppt": [office.convert_pandoc],
    ".docx": [office.convert_pandoc],
    ".doc": [office.convert_legacy_doc],
    ".odt": [office.convert_pandoc],
    ".rtf": [office.convert_pandoc, office.convert_legacy_doc],
    ".epub": [office.convert_pandoc],
    ".fb2": [office.convert_pandoc],
    ".tex": [office.convert_pandoc],
    ".org": [office.convert_pandoc],
    ".rst": [office.convert_pandoc],
    ".xlsx": [office.convert_xlsx],
    ".xlsm": [office.convert_xlsx],
    ".csv": [office.convert_csv],
    ".tsv": [office.convert_csv],
    ".html": [web.convert_file],
    ".htm": [web.convert_file],
    ".xhtml": [web.convert_file],
    ".webarchive": [web.convert_file],
    ".eml": [mail.convert_eml],
    ".emlx": [mail.convert_eml],
    ".msg": [mail.convert_eml],
    ".mbox": [mail.convert_mbox],
}

for ext in media.AUDIO_EXT | media.VIDEO_EXT:
    ROUTES[ext] = [media.convert]
for ext in image_conv.IMAGE_EXT:
    ROUTES[ext] = [image_conv.convert]
for ext in plain.TEXT_EXT | set(plain.CODE_LANG):
    ROUTES.setdefault(ext, [plain.convert])

SKIP_NAMES = {".DS_Store", "Icon\r", "Thumbs.db"}
SKIP_SUFFIXES = {".icloud", ".part", ".crdownload", ".tmp", ".lock"}


def supported(path: Path) -> bool:
    return path.suffix.lower() in ROUTES


def should_skip(path: Path) -> bool:
    return (
        path.name in SKIP_NAMES
        or path.name.startswith("._")
        or path.suffix.lower() in SKIP_SUFFIXES
    )


def is_url(target: str) -> bool:
    return target.startswith(("http://", "https://"))


def convert_source(path: Path, ctx: Context) -> ConvertResult:
    candidates = ROUTES.get(path.suffix.lower())
    if not candidates:
        # ultima spiaggia: se e' testo decodificabile lo trattiamo come tale
        try:
            path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as e:
            raise ConversionError(f"estensione non supportata: {path.suffix or '(nessuna)'}") from e
        candidates = [plain.convert]

    errors = []
    for converter in candidates:
        try:
            result = converter(path, ctx)
            if result.markdown.strip():
                return result
            errors.append(f"{converter.__module__}: output vuoto")
        except ConversionError as e:
            errors.append(f"{converter.__module__}: {e}")
            log.warning("motore %s non applicabile: %s", converter.__module__, e)
        except Exception as e:  # bug o formato inatteso: proviamo il prossimo motore
            errors.append(f"{converter.__module__}: {type(e).__name__}: {e}")
            log.warning("motore %s fallito su %s: %s", converter.__module__, path.name, e, exc_info=log.isEnabledFor(logging.DEBUG))

    raise ConversionError(" | ".join(errors))
