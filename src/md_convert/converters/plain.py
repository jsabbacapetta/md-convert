"""Testo gia' leggibile: markdown, txt, codice, JSON, YAML.

Non c'e' niente da "convertire", ma c'e' da normalizzare: il codice va in blocchi
con il linguaggio giusto, cosi' il chunker non lo spezza come fosse prosa.
"""

from __future__ import annotations

import json
from pathlib import Path

from .base import ConversionError, Context, ConvertResult

CODE_LANG = {
    ".py": "python", ".js": "javascript", ".ts": "typescript", ".tsx": "tsx", ".jsx": "jsx",
    ".sh": "bash", ".zsh": "bash", ".rb": "ruby", ".go": "go", ".rs": "rust", ".java": "java",
    ".c": "c", ".h": "c", ".cpp": "cpp", ".swift": "swift", ".sql": "sql", ".r": "r",
    ".yaml": "yaml", ".yml": "yaml", ".toml": "toml", ".json": "json", ".xml": "xml",
    ".css": "css", ".scss": "scss", ".ini": "ini", ".env": "bash", ".lua": "lua", ".php": "php",
}
TEXT_EXT = {".txt", ".text", ".log", ".rtfd", ".markdown", ".md", ".mdx", ".vtt", ".srt"}
MAX_BYTES = 8 * 1024 * 1024


def _read(path: Path) -> str:
    if path.stat().st_size > MAX_BYTES:
        raise ConversionError(f"file di testo troppo grande ({path.stat().st_size // 1024**2} MB)")
    return path.read_text(encoding="utf-8", errors="replace")


def convert(path: Path, ctx: Context) -> ConvertResult:
    ext = path.suffix.lower()
    text = _read(path)
    if not text.strip():
        raise ConversionError("file vuoto")

    if ext in (".md", ".markdown", ".mdx"):
        result = ConvertResult(markdown=text, engine="passthrough")
        result.meta["doc_type"] = "nota"
        return result

    if ext in (".srt", ".vtt"):
        return _convert_subtitles(text, ext)

    if ext == ".json":
        try:
            text = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        except json.JSONDecodeError:
            pass

    if lang := CODE_LANG.get(ext):
        result = ConvertResult(markdown=f"```{lang}\n{text.rstrip()}\n```", engine="code")
        result.meta.update(doc_type="codice", code_lang=lang)
        return result

    result = ConvertResult(markdown=text, engine="text")
    result.meta["doc_type"] = "testo"
    return result


def _convert_subtitles(text: str, ext: str) -> ConvertResult:
    """Sottotitoli -> prosa continua: i timestamp riga per riga sono rumore."""
    import re

    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.isdigit() or line.upper().startswith("WEBVTT"):
            continue
        if re.match(r"^\d{1,2}:\d{2}:\d{2}[.,]\d{3}\s*-->", line):
            continue
        lines.append(re.sub(r"<[^>]+>", "", line))

    merged, previous = [], None
    for line in lines:  # i sottotitoli ripetono spesso la riga precedente
        if line != previous:
            merged.append(line)
        previous = line
    if not merged:
        raise ConversionError("sottotitoli senza testo")

    result = ConvertResult(markdown=" ".join(merged), engine="subtitles")
    result.meta.update(doc_type="trascrizione", subtitle_format=ext.lstrip("."))
    return result
