import os
import time
from datetime import datetime

import pytest

from md_convert.config import LLMConfig, Paths, Settings
from md_convert.llm import LLM
from md_convert.state import StateStore
from md_convert.watch import exclusive, run_once, scan


@pytest.fixture
def settings(tmp_path) -> Settings:
    watch_dir = tmp_path / "inbox"
    watch_dir.mkdir()
    return Settings(
        paths=Paths(out_dir=tmp_path / "out", vault_path=tmp_path / "vault", vault_folder="01 - Inbox"),
        llm=LLMConfig(enabled=False, base_url="", text_model="", vision_model="", hard_model="",
                      timeout_s=10, max_retries=1, api_key=None),
        state_db=tmp_path / "state.db",
        ocr={}, images={}, slides={}, audio={}, markdown={}, enrich={},
        watch={"folder": str(watch_dir), "settle_seconds": 8, "notify": False},
    )


@pytest.fixture
def store(settings):
    store = StateStore(settings.state_db)
    yield store
    store.close()


def _aged(path, seconds: int) -> None:
    """Invecchia il file, cosi' supera il controllo di stabilita'."""
    past = time.time() - seconds
    os.utime(path, (past, past))


def test_scan_holds_back_files_still_being_written(settings):
    folder = settings.watch_folder
    fresh = folder / "in-arrivo.md"
    fresh.write_text("# x")
    settled = folder / "pronto.md"
    settled.write_text("# y")
    _aged(settled, 60)

    ready, waiting = scan(folder, settings.watch)

    assert [p.name for p in ready] == ["pronto.md"]
    assert [p.name for p in waiting] == ["in-arrivo.md"]


def test_scan_ignores_reserved_folders_and_system_files(settings):
    folder = settings.watch_folder
    (folder / "_convertiti" / "2026-08").mkdir(parents=True)
    archived = folder / "_convertiti" / "2026-08" / "vecchio.md"
    archived.write_text("x")
    _aged(archived, 60)
    junk = folder / ".DS_Store"
    junk.write_text("x")
    _aged(junk, 60)

    ready, _ = scan(folder, {**settings.watch, "recursive": True})
    assert ready == []


def test_converted_original_is_archived_by_month(settings, store):
    source = settings.watch_folder / "nota.md"
    source.write_text("# Titolo\n\ntesto")
    _aged(source, 60)

    report = run_once(settings, LLM(settings.llm), store, use_llm=False)

    assert report.converted == ["nota.md"]
    assert not source.exists()
    archived = settings.watch_folder / "_convertiti" / datetime.now().strftime("%Y-%m") / "nota.md"
    assert archived.exists()
    assert (settings.paths.vault_inbox).exists()


def test_failed_file_is_quarantined_with_its_reason(settings, store):
    source = settings.watch_folder / "rotto.sketch"
    source.write_bytes(b"\xff\xfe\x80\x81")
    _aged(source, 60)

    report = run_once(settings, LLM(settings.llm), store, use_llm=False)

    assert [n for n, _ in report.failed] == ["rotto.sketch"]
    quarantined = settings.watch_folder / "_falliti" / "rotto.sketch"
    assert quarantined.exists()
    error = quarantined.with_suffix(".sketch.errore.txt")
    assert "non supportata" in error.read_text()


def test_already_converted_file_is_archived_not_reconverted(settings, store):
    first = settings.watch_folder / "nota.md"
    first.write_text("# Titolo\n\ntesto")
    _aged(first, 60)
    run_once(settings, LLM(settings.llm), store, use_llm=False)

    again = settings.watch_folder / "nota.md"
    again.write_text("# Titolo\n\ntesto")
    _aged(again, 60)
    report = run_once(settings, LLM(settings.llm), store, use_llm=False)

    assert report.skipped == ["nota.md"]
    assert report.converted == []
    month = settings.watch_folder / "_convertiti" / datetime.now().strftime("%Y-%m")
    assert sorted(p.name for p in month.iterdir()) == ["nota-2.md", "nota.md"]


def test_max_files_per_run_defers_the_rest(settings, store):
    for i in range(3):
        path = settings.watch_folder / f"n{i}.md"
        path.write_text(f"# Titolo {i}\n\ntesto")
        _aged(path, 60)
    settings.watch["max_files_per_run"] = 2

    report = run_once(settings, LLM(settings.llm), store, use_llm=False)

    assert len(report.converted) == 2
    assert report.deferred == 1


def test_exclusive_lock_yields_instead_of_queueing(tmp_path):
    lock = tmp_path / "watch.lock"
    with exclusive(lock) as first:
        assert first is True
        with exclusive(lock) as second:
            assert second is False
