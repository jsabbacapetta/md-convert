"""Pagine web e file HTML locali: trafilatura estrae il contenuto principale
scartando menu, banner e footer, che altrimenti finirebbero negli embedding."""

from __future__ import annotations

import logging
from pathlib import Path

from .base import ConversionError, Context, ConvertResult

log = logging.getLogger(__name__)


def _extract(html: str, url: str | None) -> tuple[str, dict]:
    import trafilatura
    from trafilatura.settings import use_config

    cfg = use_config()
    cfg.set("DEFAULT", "EXTRACTION_TIMEOUT", "0")  # signal-based timeout: rompe fuori dal main thread

    md = trafilatura.extract(
        html,
        output_format="markdown",
        include_tables=True,
        include_images=True,
        include_links=True,
        include_formatting=True,
        with_metadata=False,
        favor_precision=True,
        url=url,
        config=cfg,
    )
    meta: dict = {}
    try:
        doc_meta = trafilatura.extract_metadata(html, default_url=url)
        if doc_meta:
            meta = {
                "web_title": doc_meta.title,
                "author": doc_meta.author,
                "date": doc_meta.date,
                "url": doc_meta.url or url,
                "sitename": doc_meta.sitename,
            }
    except Exception as e:
        log.debug("metadati web non estratti: %s", e)
    return md or "", meta


def convert_url(url: str, ctx: Context) -> ConvertResult:
    import trafilatura

    downloaded = trafilatura.fetch_url(url)
    if not downloaded:
        raise ConversionError(f"pagina non scaricabile: {url}")
    md, meta = _extract(downloaded, url)
    if not md.strip():
        raise ConversionError("nessun contenuto principale estratto dalla pagina")
    result = ConvertResult(markdown=md, engine="trafilatura")
    result.meta.update(meta)
    result.meta.setdefault("url", url)
    result.meta["doc_type"] = "web"
    return result


def convert_file(path: Path, ctx: Context) -> ConvertResult:
    html = path.read_text(encoding="utf-8", errors="replace")
    md, meta = _extract(html, None)
    if not md.strip():  # pagine molto strutturate: pandoc conserva piu' di trafilatura
        from .office import convert_pandoc

        result = convert_pandoc(path, ctx)
        result.engine = "pandoc-html"
        result.meta["doc_type"] = "web"
        return result
    result = ConvertResult(markdown=md, engine="trafilatura")
    result.meta.update({k: v for k, v in meta.items() if v})
    result.meta["doc_type"] = "web"
    return result
