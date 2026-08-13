"""Orchestrazione: da un file sorgente ai due output.

  sorgente -> motore -> markdown fedele (+ assets)
                     -> arricchimento -> markdown LLM-ready -> nota nel vault
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import assets as assets_mod
from . import mdclean, router, vault
from .config import Settings
from .converters import ConversionError, Context, ConvertResult
from .converters import web as web_conv
from .enrich import Enrichment, enrich
from .llm import LLM
from .state import StateStore
from .util import humanize_filename, leading_h1, safe_title, sha256_bytes, sha256_file, slugify, truncate

log = logging.getLogger(__name__)

TITLE_META_KEYS = ("pdf_title", "pptx_title", "web_title", "mail_subject")
MARKER = ".source-hash"


@dataclass
class Options:
    force: bool = False
    write_vault: bool = True
    write_fidelity: bool = True
    use_llm: bool = True
    dry_run: bool = False


@dataclass
class Outcome:
    source: str
    status: str  # 'converted' | 'skipped' | 'failed'
    engine: str = ""
    out_path: Path | None = None
    vault_path: Path | None = None
    message: str = ""
    warnings: list[str] = field(default_factory=list)


def _doc_dir(out_dir: Path, slug: str, source_hash: str) -> Path:
    """Una cartella per documento, stabile fra riconversioni dello stesso file."""
    base = out_dir / slug
    if not base.exists():
        return base
    marker = base / MARKER
    if marker.exists() and marker.read_text().strip() == source_hash:
        return base
    return out_dir / f"{slug}-{source_hash[:6]}"


def _resolve_title(result: ConvertResult, enrichment: Enrichment, source_name: str) -> str:
    for candidate in (
        enrichment.title,
        *(result.meta.get(k) for k in TITLE_META_KEYS),
        leading_h1(result.markdown),
    ):
        if candidate and len(str(candidate).strip()) > 3:
            return safe_title(str(candidate))
    return humanize_filename(Path(source_name))


def _build_meta(
    *, title: str, result: ConvertResult, enrichment: Enrichment, source: Path | str,
    source_hash: str, out_path: Path | None, engine: str,
) -> dict:
    lang = enrichment.lang or result.lang
    meta: dict = {
        "title": title,
        "date": enrichment.date or (result.meta.get("date") if _is_iso(result.meta.get("date")) else None),
        "created": datetime.now().isoformat(timespec="seconds"),
        "type": result.meta.get("doc_type") or "documento",
        "author": enrichment.author or result.meta.get("author"),
        "source": str(source),
        "url": result.meta.get("url"),
        "tags": enrichment.tags,
        "topics": enrichment.topics,
        # chiavi non canoniche: kb-pipeline le conserva sotto `extra`
        "lang": lang,
        "converter": engine,
        "source_hash": f"sha256:{source_hash[:16]}",
    }
    for key in ("pages", "duration", "segments", "sheets", "messages", "rows", "slides_described", "ocr_vlm_pages"):
        if result.meta.get(key):
            meta[f"src_{key}"] = result.meta[key]
    if out_path:
        meta["fidelity_path"] = str(out_path)
    return meta


def _is_iso(value) -> bool:
    return isinstance(value, str) and len(value) >= 10 and value[:4].isdigit() and value[4] == "-"


def _fidelity_note(title: str, meta: dict, body: str) -> str:
    header = vault.render_frontmatter(
        {k: meta.get(k) for k in ("title", "date", "type", "author", "source", "url", "converter")},
        wikilink_keys=(),
    )
    return f"{header}\n# {title}\n\n{body.strip()}\n"


def process(source: Path | str, settings: Settings, llm: LLM, state: StateStore,
            opts: Options) -> Outcome:
    is_url = isinstance(source, str) and router.is_url(source)
    label = source if is_url else str(source)

    if is_url:
        source_hash = sha256_bytes(source.encode())
        source_name = source
    else:
        source = Path(source)
        if router.should_skip(source):
            return Outcome(label, "skipped", message="file di sistema")
        source_hash = sha256_file(source)
        source_name = source.name

    if not opts.force and (previous := state.get(source_hash)):
        return Outcome(label, "skipped", engine=previous.engine or "",
                       out_path=Path(previous.out_path) if previous.out_path else None,
                       vault_path=Path(previous.vault_path) if previous.vault_path else None,
                       message=f"gia' convertito il {previous.converted_at[:10]}")

    if is_url:
        slug = slugify(source.split("//")[-1].replace("/", "-"))
    else:
        # l'estensione entra nello slug: documento.pdf e documento.docx sono due cose diverse
        slug = slugify(Path(source_name).stem) + (f"-{source.suffix.lstrip('.').lower()}" if source.suffix else "")
    doc_dir = _doc_dir(settings.paths.out_dir, slug, source_hash)
    ctx = Context(settings=settings, llm=llm, doc_dir=doc_dir)

    if opts.dry_run:
        return Outcome(label, "converted", engine="(dry-run)", out_path=doc_dir,
                       message="nessuna scrittura effettuata")

    try:
        result = web_conv.convert_url(source, ctx) if is_url else router.convert_source(source, ctx)
    except ConversionError as e:
        return Outcome(label, "failed", message=str(e))

    enrichment = enrich(result.markdown, source_name, llm, settings.enrich, settings.paths.vault_path) \
        if opts.use_llm else Enrichment()
    title = _resolve_title(result, enrichment, source_name)

    context_hint = truncate(enrichment.abstract or result.markdown, 400)
    assets_mod.describe_all(
        result.assets, llm, settings.images,
        context=f"{title}. {context_hint}",
        lang="inglese" if (enrichment.lang or result.lang) == "en" else "italiano",
    )

    meta = _build_meta(title=title, result=result, enrichment=enrichment, source=source,
                       source_hash=source_hash, out_path=None, engine=result.engine)

    out_path = None
    if opts.write_fidelity:
        doc_dir.mkdir(parents=True, exist_ok=True)
        (doc_dir / MARKER).write_text(source_hash)
        assets_mod.save_all(result.assets, doc_dir)
        out_path = doc_dir / f"{slug}.md"
        out_path.write_text(_fidelity_note(title, meta, result.markdown), encoding="utf-8")
        meta["fidelity_path"] = str(out_path)

    vault_path = None
    if opts.write_vault:
        orphans = mdclean.orphan_descriptions(result.markdown, result.assets)
        body = mdclean.for_ingestion(result.markdown, title, result.assets, settings.markdown)
        if orphans:
            body = f"{body}\n{orphans}"
        note = vault.build_note(title=title, meta=meta, abstract=enrichment.abstract,
                                body=body, warnings=result.warnings)
        vault_path = vault.write_note(vault.allocate_path(settings.paths.vault_inbox, title), note)

    state.put(source_hash, Path(source_name) if is_url else source, out_path, vault_path, result.engine)
    return Outcome(label, "converted", engine=result.engine, out_path=out_path,
                   vault_path=vault_path, warnings=result.warnings)


def iter_sources(targets: list[str], recursive: bool) -> list[Path | str]:
    """Espande file, cartelle e URL in una lista di sorgenti convertibili."""
    sources: list[Path | str] = []
    for target in targets:
        if router.is_url(target):
            sources.append(target)
            continue
        path = Path(target).expanduser()
        if path.is_file():
            sources.append(path)
        elif path.is_dir():
            pattern = "**/*" if recursive else "*"
            sources.extend(
                p for p in sorted(path.glob(pattern))
                if p.is_file() and not router.should_skip(p) and router.supported(p)
            )
        else:
            log.warning("percorso inesistente: %s", target)
    return sources
