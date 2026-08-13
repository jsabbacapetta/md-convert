"""Cartella di drop: un passaggio di conversione su tutto cio' che e' pronto.

Non e' un demone. Lo invoca launchd, sia su evento (WatchPaths) sia a intervallo
di sicurezza, e ogni invocazione fa una passata sola e termina. Due proprieta'
tengono in piedi la cosa:

- *stabilita'*: un file toccato da meno di `settle_seconds` viene lasciato in coda,
  perche' potrebbe essere un download a meta' o una copia in corso;
- *mutua esclusione*: un lock non bloccante fa uscire subito le invocazioni
  sovrapposte, che con WatchPaths arrivano a raffica.
"""

from __future__ import annotations

import fcntl
import logging
import shutil
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import router
from .config import Settings
from .llm import LLM
from .pipeline import Options, process
from .state import StateStore

log = logging.getLogger(__name__)


@dataclass
class WatchReport:
    converted: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)
    deferred: int = 0  # oltre max_files_per_run: restano per il giro dopo

    @property
    def touched(self) -> int:
        return len(self.converted) + len(self.failed)


@contextmanager
def exclusive(lock_path: Path):
    """Cede il turno invece di accodarsi: la prossima invocazione fara' il lavoro."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("w")
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        handle.close()


def _reserved(folder: Path, cfg: dict) -> set[str]:
    return {cfg.get("processed_subdir", "_convertiti"), cfg.get("failed_subdir", "_falliti")}


def scan(folder: Path, cfg: dict) -> tuple[list[Path], list[Path]]:
    """Ritorna (pronti, in attesa di stabilizzarsi)."""
    settle = cfg.get("settle_seconds", 8)
    recursive = cfg.get("recursive", False)
    reserved = _reserved(folder, cfg)
    now = time.time()

    ready, waiting = [], []
    for path in sorted(folder.rglob("*") if recursive else folder.glob("*")):
        if not path.is_file() or router.should_skip(path):
            continue
        if reserved & set(path.relative_to(folder).parts[:-1]):
            continue
        try:
            if now - path.stat().st_mtime < settle:
                waiting.append(path)
                continue
        except OSError:
            continue
        ready.append(path)
    return ready, waiting


def _move(path: Path, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / path.name
    n = 2
    while target.exists():
        target = dest_dir / f"{path.stem}-{n}{path.suffix}"
        n += 1
    shutil.move(str(path), str(target))
    return target


def notify(message: str) -> None:
    try:
        subprocess.run(
            ["osascript", "-e", f'display notification {message!r} with title "md-convert"'],
            capture_output=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as e:
        log.debug("notifica non inviata: %s", e)


def run_once(settings: Settings, llm: LLM, state: StateStore, *, use_llm: bool = True) -> WatchReport:
    cfg = settings.watch
    folder = settings.watch_folder
    report = WatchReport()

    if not folder.is_dir():
        log.warning("cartella watch inesistente: %s", folder)
        return report

    processed_dir = folder / cfg.get("processed_subdir", "_convertiti") / datetime.now().strftime("%Y-%m")
    failed_dir = folder / cfg.get("failed_subdir", "_falliti")
    opts = Options(force=False, use_llm=use_llm)
    cap = cfg.get("max_files_per_run", 0)

    # Un file arrivato durante la passata non puo' restare in coda fino al giro di
    # sicurezza (fino a 15 minuti dopo): la passata stessa lo aspetta stabilizzarsi.
    deadline = time.monotonic() + cfg.get("max_settle_wait", 120)
    ready, waiting = scan(folder, cfg)
    while True:
        if cap:
            room = cap - report.touched - len(report.skipped)
            if len(ready) > room:
                report.deferred = len(ready) - max(0, room)
                ready = ready[: max(0, room)]

        _convert_batch(ready, settings, llm, state, opts, processed_dir, failed_dir, report)

        if not waiting or report.deferred or time.monotonic() >= deadline:
            report.waiting = [p.name for p in waiting]
            break
        time.sleep(min(cfg.get("settle_seconds", 8), max(1.0, deadline - time.monotonic())))
        ready, waiting = scan(folder, cfg)

    if cfg.get("notify", True) and report.touched:
        parts = [f"{len(report.converted)} convertiti"]
        if report.failed:
            parts.append(f"{len(report.failed)} falliti")
        notify(", ".join(parts))

    return report


def _convert_batch(paths, settings, llm, state, opts, processed_dir: Path, failed_dir: Path,
                   report: WatchReport) -> None:
    for path in paths:
        try:
            outcome = process(path, settings, llm, state, opts)
        except Exception as e:  # un file rotto non deve fermare la passata
            log.exception("errore non gestito su %s", path.name)
            outcome = None
            reason = f"{type(e).__name__}: {e}"
        else:
            reason = outcome.message

        if outcome is not None and outcome.status == "converted":
            _move(path, processed_dir)
            report.converted.append(path.name)
        elif outcome is not None and outcome.status == "skipped":
            # gia' convertito in passato: l'originale va comunque tolto dalla coda
            _move(path, processed_dir)
            report.skipped.append(path.name)
        else:
            target = _move(path, failed_dir)
            target.with_suffix(target.suffix + ".errore.txt").write_text(
                f"{datetime.now().isoformat(timespec='seconds')}\n{path.name}\n\n{reason}\n"
            )
            report.failed.append((path.name, reason))
