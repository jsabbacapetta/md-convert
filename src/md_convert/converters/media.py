"""Audio e video: trascrizione locale con Whisper (MLX, GPU Apple Silicon).

Il trascritto grezzo e' un muro di testo inutile per il retrieval: viene spezzato
in blocchi da ~block_chars con un heading di timestamp, cosi' il chunker della
kb-pipeline trova confini sensati e ogni chunk resta ancorato al minutaggio.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..util import fmt_timestamp, truncate
from .base import ConversionError, Context, ConvertResult

log = logging.getLogger(__name__)

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".mpg", ".mpeg"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg", ".opus", ".aiff", ".wma", ".caf"}


def _extract_audio(path: Path, dest: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ConversionError("ffmpeg non installato: brew install ffmpeg")
    proc = subprocess.run(
        [ffmpeg, "-nostdin", "-y", "-i", str(path), "-vn",
         "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dest)],
        capture_output=True, text=True, timeout=3600,
    )
    if proc.returncode != 0 or not dest.exists():
        raise ConversionError(f"ffmpeg: {proc.stderr.strip()[-300:]}")


def _blocks(segments: list[dict], block_chars: int) -> list[tuple[float, str]]:
    blocks: list[tuple[float, str]] = []
    start, buffer = None, []
    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        if start is None:
            start = seg.get("start", 0.0)
        buffer.append(text)
        if sum(len(t) + 1 for t in buffer) >= block_chars:
            blocks.append((start, " ".join(buffer)))
            start, buffer = None, []
    if buffer:
        blocks.append((start or 0.0, " ".join(buffer)))
    return blocks


def convert(path: Path, ctx: Context) -> ConvertResult:
    try:
        import mlx_whisper
    except ImportError as e:
        raise ConversionError(
            "mlx-whisper non installato: uv sync --extra audio (dentro il progetto)"
        ) from e

    cfg = ctx.settings.audio
    is_video = path.suffix.lower() in VIDEO_EXT

    with tempfile.TemporaryDirectory() as tmp:
        audio = Path(tmp) / "audio.wav"
        if is_video or path.suffix.lower() not in (".wav",):
            _extract_audio(path, audio)
        else:
            audio = path

        log.info("trascrizione con %s (puo' richiedere qualche minuto)", cfg.get("model"))
        transcription = mlx_whisper.transcribe(
            str(audio),
            path_or_hf_repo=cfg.get("model", "mlx-community/whisper-large-v3-turbo"),
            word_timestamps=False,
            condition_on_previous_text=False,
        )

    segments = transcription.get("segments") or []
    full_text = (transcription.get("text") or "").strip()
    if not full_text:
        raise ConversionError("nessun parlato riconosciuto")

    blocks = _blocks(segments, cfg.get("block_chars", 1200)) if segments else [(0.0, full_text)]
    sections = []
    for start, text in blocks:
        preview = truncate(" ".join(text.split()[:8]), 60)
        sections.append(f"## [{fmt_timestamp(start)}] {preview}\n\n{text}")

    duration = segments[-1].get("end", 0.0) if segments else 0.0
    result = ConvertResult(markdown="\n\n".join(sections), engine="mlx-whisper")
    result.meta.update(
        doc_type="video" if is_video else "audio",
        lang=transcription.get("language") or None,
        duration=fmt_timestamp(duration) if duration else None,
        segments=len(segments),
    )
    return result
