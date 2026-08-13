"""OCR locale tramite Vision.framework di macOS.

Gratuito, offline e molto buono su italiano e inglese: e' il motore OCR primario,
il VLM cloud interviene solo quando questo rende poco (vedi ocr.vlm_fallback_chars).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

_UNAVAILABLE_REASON: str | None = None

try:  # pyobjc non e' importabile fuori da macOS
    import Quartz
    import Vision
    from Foundation import NSURL
except ImportError as e:  # pragma: no cover
    _UNAVAILABLE_REASON = str(e)


@dataclass
class OCRResult:
    text: str
    confidence: float
    lines: int

    def __bool__(self) -> bool:
        return bool(self.text.strip())


def available() -> bool:
    return _UNAVAILABLE_REASON is None


def _cg_image(source: Path | bytes):
    if isinstance(source, Path):
        provider = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(source)), None)
    else:
        provider = Quartz.CGImageSourceCreateWithData(source, None)
    if provider is None:
        raise ValueError("immagine non leggibile da CoreGraphics")
    cg = Quartz.CGImageSourceCreateImageAtIndex(provider, 0, None)
    if cg is None:
        raise ValueError("immagine non decodificabile")
    return cg


def ocr(source: Path | bytes, languages: list[str] | None = None) -> OCRResult:
    """Riconoscimento testo. Le osservazioni sono riordinate per posizione:
    Vision le restituisce in ordine di lettura ma non lo garantisce su layout misti."""
    if not available():
        raise RuntimeError(f"Vision.framework non disponibile: {_UNAVAILABLE_REASON}")

    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setRecognitionLanguages_(languages or ["it-IT", "en-US"])
    request.setUsesLanguageCorrection_(True)

    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(_cg_image(source), {})
    ok, err = handler.performRequests_error_([request], None)
    if not ok:
        raise RuntimeError(f"OCR fallito: {err}")

    observations = request.results() or []
    rows: list[tuple[float, float, str, float]] = []
    for obs in observations:
        candidates = obs.topCandidates_(1)
        if not candidates or len(candidates) == 0:
            continue
        best = candidates[0]
        box = obs.boundingBox()
        # origin.y cresce verso l'alto: negativo per ordinare dall'alto in basso
        rows.append((-box.origin.y, box.origin.x, best.string(), best.confidence()))

    rows.sort(key=lambda r: (round(r[0], 2), r[1]))
    text = "\n".join(r[2] for r in rows)
    confidence = sum(r[3] for r in rows) / len(rows) if rows else 0.0
    return OCRResult(text=text, confidence=confidence, lines=len(rows))
