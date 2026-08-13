"""PDF: tre percorsi distinti perche' sono tre problemi distinti.

  documento nativo -> Docling (tabelle e struttura) con fallback PyMuPDF
  slide            -> una sezione per slide, testo + descrizione VLM del visivo
  scansione        -> Vision.framework per pagina, VLM di recupero se rende poco
"""

from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz

from .. import macvision
from ..assets import Asset, dedupe, filter_significant
from ..mdclean import rewrap, strip_leading_title, strip_page_numbers, strip_repeated_lines
from ..util import truncate
from .base import LANG_NAME, ConversionError, Context, ConvertResult, detect_lang

log = logging.getLogger(__name__)

OCR_CLEANUP_PROMPT = """Questa e' una pagina di documento. Trascrivila in Markdown.

Regole:
- Riporta il testo fedelmente, senza riassumere, commentare o aggiungere nulla.
- Usa heading Markdown per i titoli di sezione, liste per gli elenchi.
- Le tabelle vanno rese come tabelle Markdown.
- Ignora numeri di pagina, intestazioni e pie' di pagina ricorrenti.
- Se la pagina e' vuota o illeggibile, rispondi con: (pagina vuota)
- Non racchiudere la risposta in un blocco di codice."""

SLIDE_PROMPT = """Questa e' una slide di una presentazione. Descrivila in {lang} per un indice di ricerca.

Regole:
- Trascrivi tutto il testo visibile, mantenendo la gerarchia (titolo, punti elenco).
- Descrivi grafici, schemi e diagrammi: cosa mostrano, quali relazioni, quali valori.
- Niente preamboli, niente commenti sulla grafica o sui colori.
- Non racchiudere la risposta in un blocco di codice."""


@dataclass
class PdfProfile:
    kind: str  # 'document' | 'slides' | 'scanned'
    pages: int
    chars_per_page: float
    landscape_ratio: float


def profile(doc: fitz.Document, settings) -> PdfProfile:
    pages = doc.page_count
    sample = range(min(pages, 25))
    chars = sum(len(doc[i].get_text("text")) for i in sample)
    chars_per_page = chars / max(1, len(sample))
    landscape = sum(1 for i in sample if doc[i].rect.width > doc[i].rect.height * 1.15)
    landscape_ratio = landscape / max(1, len(sample))

    # L'ordine conta: un mazzo di slide con poco testo (o scansionato) va comunque
    # trattato come slide, non come documento scansionato, perche' il contenuto sta
    # nel visivo e la resa per-slide e' migliore.
    is_slides = (
        settings.slides.get("enabled", True)
        and landscape_ratio > 0.8
        and pages >= 3
        and chars_per_page < 900
    )
    if is_slides:
        kind = "slides"
    elif chars_per_page < settings.ocr.get("scanned_threshold_chars", 120):
        kind = "scanned"
    else:
        kind = "document"
    return PdfProfile(kind, pages, chars_per_page, landscape_ratio)


# --------------------------------------------------------------------------- immagini


def extract_images(doc: fitz.Document, ctx: Context) -> list[Asset]:
    if not ctx.settings.images.get("extract", True):
        return []
    assets: list[Asset] = []
    for pno in range(doc.page_count):
        page = doc[pno]
        for idx, info in enumerate(page.get_images(full=True)):
            xref = info[0]
            try:
                raw = doc.extract_image(xref)
            except Exception as e:  # immagini corrotte o con filtri esotici
                log.debug("immagine xref %s non estraibile: %s", xref, e)
                continue
            ext = raw.get("ext", "png")
            assets.append(
                Asset(
                    rel_path=f"assets/p{pno + 1:03d}-{idx + 1}.{ext}",
                    data=raw["image"],
                    width=raw.get("width", 0),
                    height=raw.get("height", 0),
                    page=pno + 1,
                )
            )
    page_area = doc[0].rect.width * doc[0].rect.height * 4 if doc.page_count else None
    return filter_significant(dedupe(assets), ctx.settings.images, doc.page_count, page_area)


# --------------------------------------------------------------------------- documento


@contextmanager
def _quiet():
    """docling tira dentro torch, transformers e rapidocr, che installano handler
    propri all'import: alzare il livello dei singoli logger non basta, perche'
    nascono durante la conversione. Si zittisce tutto sotto ERROR per la durata."""
    logging.disable(logging.WARNING)
    try:
        yield
    finally:
        logging.disable(logging.NOTSET)


def _docling_markdown(path: Path) -> str:
    from docling.document_converter import DocumentConverter

    with _quiet():
        result = DocumentConverter().convert(str(path))
    md = result.document.export_to_markdown()
    if not md or len(md.strip()) < 40:
        raise ConversionError("docling ha prodotto un markdown vuoto")
    return md


def _pymupdf_markdown(doc: fitz.Document) -> str:
    """Fallback: blocchi di testo con euristica minima sui titoli."""
    pages = []
    for page in doc:
        blocks = page.get_text("blocks")
        lines = []
        for b in sorted(blocks, key=lambda b: (round(b[1], 1), b[0])):
            text = b[4].strip()
            if text:
                lines.append(re.sub(r"[ \t]*\n[ \t]*", "\n", text))
        pages.append("\n\n".join(lines))
    pages = strip_repeated_lines(pages)
    return "\n\n".join(pages)


def convert_document(path: Path, doc: fitz.Document, ctx: Context, result: ConvertResult) -> str:
    try:
        md = _docling_markdown(path)
        result.engine = "docling"
    except Exception as e:
        log.warning("docling non utilizzabile (%s), passo a PyMuPDF", e)
        result.warn(f"docling non utilizzabile: {e}")
        md = _pymupdf_markdown(doc)
        result.engine = "pymupdf"

    # Docling segna le figure con <!-- image -->: le sostituiamo, in ordine, con
    # le immagini che abbiamo estratto noi (PyMuPDF le restituisce in ordine di pagina).
    significant = [a for a in result.assets if a.significant]
    placeholders = md.count("<!-- image -->")
    if placeholders and significant:
        it = iter(significant)
        md = re.sub(
            r"<!-- image -->",
            lambda _: (lambda a: f"![]({a.rel_path})" if a else "")(next(it, None)),
            md,
        )
        if placeholders != len(significant):
            result.warn(
                f"{placeholders} segnaposto immagine contro {len(significant)} immagini estratte: "
                "l'associazione figura/posizione puo' essere imprecisa"
            )
    else:
        md = md.replace("<!-- image -->", "")
    return md


# --------------------------------------------------------------------------- slide


def convert_slides(doc: fitz.Document, ctx: Context, result: ConvertResult) -> str:
    threshold = ctx.settings.slides.get("describe_below_chars", 350)
    lang = LANG_NAME.get(detect_lang("\n".join(p.get_text("text") for p in doc)), "italiano")
    prompt = SLIDE_PROMPT.format(lang=lang)
    described = 0

    sections = []
    for pno, page in enumerate(doc, 1):
        text = page.get_text("text").strip()
        lines = [l for l in text.splitlines()]
        title = next((l.strip() for l in lines if l.strip()), "")
        heading = f"## Slide {pno}" + (f" — {truncate(title, 70)}" if title else "")
        # il titolo e' gia' nell'heading: ripeterlo nel corpo raddoppia il testo nei chunk
        if title:
            text = strip_leading_title(text, title)
        body = [text] if text else []

        # Slide povera di testo = slide grafica: il contenuto sta nell'immagine.
        if ctx.use_llm and len(text) < threshold:
            pix = page.get_pixmap(dpi=140)
            answer = ctx.llm.vision(prompt, [pix.tobytes("png")])
            if answer:
                described += 1
                # il VLM ripete il titolo della slide, che e' gia' nell'heading
                body = [strip_leading_title(answer.strip(), title)]

        sections.append(heading + "\n\n" + ("\n\n".join(body) if body else "*(slide senza contenuto testuale)*"))

    if described:
        result.meta["slides_described"] = described
    result.engine = "pymupdf+vlm" if described else "pymupdf-slides"
    return "\n\n".join(sections)


# --------------------------------------------------------------------------- scansione


def convert_scanned(doc: fitz.Document, ctx: Context, result: ConvertResult) -> str:
    ocr_cfg = ctx.settings.ocr
    dpi = ocr_cfg.get("render_dpi", 220)
    languages = ocr_cfg.get("languages", ["it-IT", "en-US"])
    fallback_chars = ocr_cfg.get("vlm_fallback_chars", 80)

    if not macvision.available():
        raise ConversionError("OCR locale non disponibile: manca pyobjc-framework-Vision")

    pages, vlm_pages = [], 0
    for pno, page in enumerate(doc, 1):
        png = page.get_pixmap(dpi=dpi).tobytes("png")
        try:
            ocr_result = macvision.ocr(png, languages)
            text = ocr_result.text
        except Exception as e:
            log.warning("OCR pagina %d fallito: %s", pno, e)
            text = ""

        if len(text.strip()) < fallback_chars and ctx.use_llm:
            answer = ctx.llm.vision(
                OCR_CLEANUP_PROMPT, [png], model=ctx.settings.llm.hard_model, max_tokens=4000
            )
            if answer and len(answer.strip()) > len(text.strip()):
                text = answer.strip()
                vlm_pages += 1

        pages.append(text.strip())

    if not any(pages):
        raise ConversionError("nessun testo riconosciuto: PDF illeggibile o pagine vuote")

    # i numeri di pagina vanno tolti prima del rewrap, o finiscono incollati al testo
    pages = [rewrap(strip_page_numbers(p)) for p in strip_repeated_lines(pages)]
    result.meta["ocr_vlm_pages"] = vlm_pages
    result.meta["doc_type"] = "scansione"
    result.engine = "vision-ocr" + ("+vlm" if vlm_pages else "")
    if vlm_pages:
        result.warn(f"{vlm_pages} pagine recuperate col modello vision")
    return "\n\n".join(p for p in pages if p.strip())


# --------------------------------------------------------------------------- entry point


def convert(path: Path, ctx: Context) -> ConvertResult:
    doc = fitz.open(path)
    try:
        prof = profile(doc, ctx.settings)
        info = doc.metadata or {}
        result = ConvertResult(
            markdown="",
            engine="pdf",
            meta={
                "pages": prof.pages,
                "doc_type": "slides" if prof.kind == "slides" else "pdf",
                "pdf_profile": prof.kind,
                "author": (info.get("author") or "").strip() or None,
                "pdf_title": (info.get("title") or "").strip() or None,
                "date": (info.get("creationDate") or "").strip() or None,
            },
        )
        # Solo i PDF-documento hanno figure distinguibili dal testo. In una scansione
        # l'"immagine" e' la pagina intera: descriverla duplica l'OCR e costa una
        # chiamata VLM per pagina. Nelle slide il visivo lo rende gia' convert_slides.
        result.assets = extract_images(doc, ctx) if prof.kind == "document" else []

        if prof.kind == "scanned":
            result.markdown = convert_scanned(doc, ctx, result)
        elif prof.kind == "slides":
            result.markdown = convert_slides(doc, ctx, result)
        else:
            result.markdown = convert_document(path, doc, ctx, result)
        return result
    finally:
        doc.close()
