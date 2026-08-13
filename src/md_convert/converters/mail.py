"""Email singole (.eml) e archivi (.mbox).

Le intestazioni diventano una tabella in testa: mittente e data sono meta che
vuoi vedere nel chunk, non frontmatter da sole.
"""

from __future__ import annotations

import email
import email.policy
import logging
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from pathlib import Path

from ..assets import Asset, dedupe, filter_significant
from ..util import truncate
from .base import ConversionError, Context, ConvertResult

log = logging.getLogger(__name__)

HEADERS = [("Da", "From"), ("A", "To"), ("Cc", "Cc"), ("Data", "Date"), ("Oggetto", "Subject")]
MAX_MBOX_MESSAGES = 500


def _body_markdown(msg: EmailMessage, ctx: Context) -> str:
    html_part = msg.get_body(preferencelist=("html",))
    text_part = msg.get_body(preferencelist=("plain",))

    if html_part is not None:
        import trafilatura

        html = html_part.get_content()
        md = trafilatura.extract(html, output_format="markdown", include_tables=True,
                                 include_links=True, favor_precision=False)
        if md and md.strip():
            return md.strip()
    if text_part is not None:
        return text_part.get_content().strip()
    return ""


def _attachments(msg: EmailMessage, prefix: str) -> tuple[list[Asset], list[str]]:
    assets, names = [], []
    for n, part in enumerate(msg.iter_attachments(), 1):
        filename = part.get_filename() or f"allegato-{n}"
        names.append(filename)
        if part.get_content_maintype() == "image":
            payload = part.get_payload(decode=True) or b""
            if payload:
                from .office import _image_size

                w, h = _image_size(payload)
                assets.append(Asset(rel_path=f"assets/{prefix}{filename}", data=payload, width=w, height=h))
    return assets, names


def _render(msg: EmailMessage, ctx: Context, prefix: str = "") -> tuple[str, dict, list[Asset]]:
    rows = [(label, msg.get(key, "").strip()) for label, key in HEADERS]
    header_md = "\n".join(f"- **{label}:** {value}" for label, value in rows if value)

    body = _body_markdown(msg, ctx)
    assets, names = _attachments(msg, prefix)
    parts = [header_md, "", body]
    if names:
        parts += ["", "**Allegati:** " + ", ".join(names)]

    date = None
    if raw_date := msg.get("Date"):
        try:
            date = parsedate_to_datetime(raw_date).isoformat(timespec="seconds")
        except (TypeError, ValueError):
            date = raw_date

    meta = {
        "author": msg.get("From", "").strip() or None,
        "date": date,
        "mail_subject": msg.get("Subject", "").strip() or None,
    }
    return "\n".join(parts).strip(), meta, assets


def convert_eml(path: Path, ctx: Context) -> ConvertResult:
    msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    body, meta, assets = _render(msg, ctx)
    if not body.strip():
        raise ConversionError("email senza corpo leggibile")
    assets = filter_significant(dedupe(assets), ctx.settings.images)
    result = ConvertResult(markdown=body, engine="email", assets=assets)
    result.meta.update(meta)
    result.meta["doc_type"] = "email"
    return result


def convert_mbox(path: Path, ctx: Context) -> ConvertResult:
    import mailbox

    box = mailbox.mbox(str(path), factory=None)
    sections, assets = [], []
    count = 0
    for key in box.iterkeys():
        if count >= MAX_MBOX_MESSAGES:
            break
        try:
            raw = box.get_bytes(key)
            msg = email.message_from_bytes(raw, policy=email.policy.default)
            body, meta, msg_assets = _render(msg, ctx, prefix=f"m{count + 1:03d}-")
        except Exception as e:
            log.warning("messaggio %s non parsabile: %s", key, e)
            continue
        subject = meta.get("mail_subject") or "(senza oggetto)"
        sections.append(f"## {truncate(subject, 80)}\n\n{body}")
        assets.extend(msg_assets)
        count += 1

    if not sections:
        raise ConversionError("nessun messaggio leggibile nell'archivio")
    assets = filter_significant(dedupe(assets), ctx.settings.images)
    result = ConvertResult(markdown="\n\n".join(sections), engine="mbox", assets=assets)
    result.meta.update(doc_type="archivio-email", messages=count)
    if count >= MAX_MBOX_MESSAGES:
        result.warn(f"archivio troncato a {MAX_MBOX_MESSAGES} messaggi")
    return result
