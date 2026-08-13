"""Il profilo del PDF decide il motore e quante immagini finiscono al VLM."""

import io

import pymupdf
import pytest
from PIL import Image

from md_convert.config import LLMConfig, Paths, Settings
from md_convert.converters.base import Context
from md_convert.converters.pdf import convert, profile
from md_convert.llm import LLM


@pytest.fixture
def ctx(tmp_path) -> Context:
    settings = Settings(
        paths=Paths(out_dir=tmp_path / "out", vault_path=tmp_path / "vault", vault_folder="01 - Inbox"),
        llm=LLMConfig(enabled=False, base_url="", text_model="", vision_model="", hard_model="",
                      timeout_s=10, max_retries=1, api_key=None),
        state_db=tmp_path / "state.db",
        ocr={}, images={}, slides={}, audio={}, markdown={}, enrich={},
    )
    return Context(settings=settings, llm=LLM(settings.llm), doc_dir=tmp_path / "doc")


def _png(width=1200, height=1600) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def _scanned_pdf(path, pages=4):
    """Un PDF di testo rasterizzato: e' l'unico modo di ottenere glifi che l'OCR
    legga davvero (il font di default di PIL e' troppo piccolo per Vision)."""
    source = pymupdf.open()
    for i in range(pages):
        page = source.new_page(width=595, height=842)
        page.insert_text((60, 120), f"Pagina {i + 1}\nIl modello sposta il carico "
                                    "cognitivo sul partecipante.", fontsize=18)

    doc = pymupdf.open()
    for page in source:
        raster = doc.new_page(width=page.rect.width, height=page.rect.height)
        raster.insert_image(raster.rect, stream=page.get_pixmap(dpi=150).tobytes("png"))
    doc.save(path)
    doc.close()
    source.close()


def _slides_pdf(path, pages=4):
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page(width=960, height=540)
        page.insert_text((60, 120), f"Titolo {i}", fontsize=30)
    doc.save(path)
    doc.close()


def _document_pdf(path, pages=4):
    doc = pymupdf.open()
    body = "\n".join(["Testo di corpo abbastanza lungo da non sembrare una scansione."] * 12)
    for _ in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((60, 100), body, fontsize=10)
        page.insert_image(pymupdf.Rect(60, 500, 460, 700), stream=_png(800, 600))
    doc.save(path)
    doc.close()


def test_profile_recognises_the_three_shapes(tmp_path, ctx):
    _scanned_pdf(tmp_path / "scan.pdf")
    _slides_pdf(tmp_path / "slides.pdf")
    _document_pdf(tmp_path / "doc.pdf")

    for name, expected in (("scan.pdf", "scanned"), ("slides.pdf", "slides"), ("doc.pdf", "document")):
        with pymupdf.open(tmp_path / name) as doc:
            assert profile(doc, ctx.settings).kind == expected, name


def test_scanned_pages_are_not_extracted_as_images(tmp_path, ctx):
    """Ogni pagina di una scansione e' un'immagine: descriverle costerebbe una
    chiamata VLM per pagina, duplicando quello che l'OCR ha gia' letto."""
    _scanned_pdf(tmp_path / "scan.pdf")
    result = convert(tmp_path / "scan.pdf", ctx)
    assert result.assets == []


def test_document_figures_are_extracted(tmp_path, ctx):
    _document_pdf(tmp_path / "doc.pdf")
    result = convert(tmp_path / "doc.pdf", ctx)
    assert any(a.significant for a in result.assets)
