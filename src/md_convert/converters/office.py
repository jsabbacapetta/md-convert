"""Office ed ebook.

DOCX/ODT/RTF/EPUB passano da pandoc con --extract-media: e' l'unico percorso che
conserva la posizione delle immagini dentro il flusso del testo. PPTX e XLSX
hanno una struttura propria (slide, fogli) che vale la pena rendere esplicita.
"""

from __future__ import annotations

import io
import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..assets import Asset, dedupe, filter_significant
from ..util import truncate
from .base import ConversionError, Context, ConvertResult

log = logging.getLogger(__name__)

PANDOC_FORMATS = {
    ".docx": "docx",
    ".odt": "odt",
    ".rtf": "rtf",
    ".epub": "epub",
    ".fb2": "fb2",
    ".tex": "latex",
    ".org": "org",
    ".rst": "rst",
    ".textile": "textile",
}
MAX_SHEET_ROWS = 800
MAX_SHEET_COLS = 40


def _image_size(data: bytes) -> tuple[int, int]:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            return im.size
    except Exception:
        return (0, 0)


def _require_pandoc() -> str:
    exe = shutil.which("pandoc")
    if not exe:
        raise ConversionError("pandoc non installato: brew install pandoc")
    return exe


# --------------------------------------------------------------------------- pandoc


def convert_pandoc(path: Path, ctx: Context) -> ConvertResult:
    exe = _require_pandoc()
    fmt = PANDOC_FORMATS.get(path.suffix.lower(), None)

    with tempfile.TemporaryDirectory() as tmp:
        cmd = [exe, "--to=gfm", "--wrap=none", "--markdown-headings=atx",
               f"--extract-media={tmp}", str(path)]
        if fmt:
            cmd.insert(1, f"--from={fmt}")
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            raise ConversionError(f"pandoc: {proc.stderr.strip()[:300]}")
        md = proc.stdout

        assets: list[Asset] = []
        for n, media in enumerate(sorted(Path(tmp).rglob("*")), 1):
            if not media.is_file():
                continue
            data = media.read_bytes()
            w, h = _image_size(data)
            rel = f"assets/{n:03d}{media.suffix.lower() or '.png'}"
            assets.append(Asset(rel_path=rel, data=data, width=w, height=h))
            # pandoc referenzia il percorso assoluto della temp dir
            md = md.replace(str(media), rel).replace(str(media.relative_to(tmp)), rel)

    assets = filter_significant(dedupe(assets), ctx.settings.images)
    result = ConvertResult(markdown=md, engine="pandoc", assets=assets)
    result.meta["doc_type"] = "ebook" if path.suffix.lower() in (".epub", ".fb2") else "documento"
    return result


def convert_legacy_doc(path: Path, ctx: Context) -> ConvertResult:
    """.doc e .wordml: textutil (nativo macOS) verso docx, poi pandoc."""
    if not shutil.which("textutil"):
        raise ConversionError("textutil non disponibile")
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / (path.stem + ".docx")
        proc = subprocess.run(
            ["textutil", "-convert", "docx", "-output", str(target), str(path)],
            capture_output=True, text=True, timeout=300,
        )
        if proc.returncode != 0 or not target.exists():
            raise ConversionError(f"textutil: {proc.stderr.strip()[:200]}")
        result = convert_pandoc(target, ctx)
    result.engine = "textutil+pandoc"
    return result


# --------------------------------------------------------------------------- pptx


def _shape_markdown(shape) -> str:
    from pptx.util import Emu  # noqa: F401  (import tardivo, pptx e' opzionale a runtime)

    if shape.has_table:
        rows = [[cell.text.strip().replace("\n", " ") for cell in row.cells] for row in shape.table.rows]
        if not rows:
            return ""
        header, body = rows[0], rows[1:]
        out = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
        out += ["| " + " | ".join(r) + " |" for r in body]
        return "\n".join(out)

    if not shape.has_text_frame:
        return ""
    lines = []
    for para in shape.text_frame.paragraphs:
        text = "".join(run.text for run in para.runs).strip() or para.text.strip()
        if not text:
            continue
        lines.append(("  " * max(0, para.level) + "- " + text) if para.level or len(lines) else text)
    return "\n".join(lines)


def convert_pptx(path: Path, ctx: Context) -> ConvertResult:
    from pptx import Presentation

    prs = Presentation(str(path))
    sections, assets = [], []

    for idx, slide in enumerate(prs.slides, 1):
        blocks, title = [], ""
        for shape in slide.shapes:
            if shape.shape_type == 13 or getattr(shape, "image", None) is not None:  # PICTURE
                try:
                    image = shape.image
                except Exception:
                    continue
                rel = f"assets/slide{idx:03d}-{len(assets) + 1}.{image.ext}"
                w, h = _image_size(image.blob)
                assets.append(Asset(rel_path=rel, data=image.blob, width=w, height=h, page=idx))
                blocks.append(f"![]({rel})")
                continue
            text = _shape_markdown(shape)
            if not text:
                continue
            if not title and shape == slide.shapes.title:
                title = text.splitlines()[0]
            else:
                blocks.append(text)

        heading = f"## Slide {idx}" + (f" — {truncate(title, 70)}" if title else "")
        if slide.has_notes_slide and (notes := slide.notes_slide.notes_text_frame.text.strip()):
            blocks.append(f"**Note del relatore.** {notes}")
        sections.append(heading + "\n\n" + ("\n\n".join(blocks) or "*(slide senza contenuto testuale)*"))

    assets = filter_significant(dedupe(assets), ctx.settings.images, len(prs.slides))
    result = ConvertResult(markdown="\n\n".join(sections), engine="python-pptx", assets=assets)
    result.meta.update(doc_type="slides", pages=len(prs.slides))
    core = prs.core_properties
    result.meta["author"] = (core.author or "").strip() or None
    result.meta["pptx_title"] = (core.title or "").strip() or None
    return result


# --------------------------------------------------------------------------- xlsx


def convert_xlsx(path: Path, ctx: Context) -> ConvertResult:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), read_only=True, data_only=True)
    result = ConvertResult(markdown="", engine="openpyxl")
    sections = []

    for ws in wb.worksheets:
        rows = []
        for r, row in enumerate(ws.iter_rows(values_only=True)):
            if r >= MAX_SHEET_ROWS:
                result.warn(f"foglio '{ws.title}' troncato a {MAX_SHEET_ROWS} righe")
                break
            cells = ["" if v is None else str(v).replace("|", "\\|").replace("\n", " ") for v in row[:MAX_SHEET_COLS]]
            if any(c.strip() for c in cells):
                rows.append(cells)
        if not rows:
            continue

        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        header, body = rows[0], rows[1:]
        table = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
        table += ["| " + " | ".join(r) + " |" for r in body]
        sections.append(f"## {ws.title}\n\n" + "\n".join(table))

    wb.close()
    if not sections:
        raise ConversionError("nessun foglio con contenuto")
    result.markdown = "\n\n".join(sections)
    result.meta.update(doc_type="foglio-di-calcolo", sheets=len(sections))
    return result


def convert_csv(path: Path, ctx: Context) -> ConvertResult:
    import csv

    with path.open(newline="", encoding="utf-8", errors="replace") as fh:
        sample = fh.read(8192)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = []
        for i, row in enumerate(csv.reader(fh, dialect)):
            if i >= MAX_SHEET_ROWS:
                break
            rows.append([c.replace("|", "\\|").replace("\n", " ") for c in row[:MAX_SHEET_COLS]])

    if not rows:
        raise ConversionError("CSV vuoto")
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    table = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join("---" for _ in rows[0]) + " |"]
    table += ["| " + " | ".join(r) + " |" for r in rows[1:]]

    result = ConvertResult(markdown="\n".join(table), engine="csv")
    result.meta.update(doc_type="tabella", rows=len(rows))
    if len(rows) >= MAX_SHEET_ROWS:
        result.warn(f"CSV troncato a {MAX_SHEET_ROWS} righe")
    return result
