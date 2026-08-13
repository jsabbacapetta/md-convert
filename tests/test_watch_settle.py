"""La passata deve raccogliere anche i file arrivati mentre era gia' iniziata."""

import os
import time

import pytest

from md_convert.config import LLMConfig, Paths, Settings
from md_convert.llm import LLM
from md_convert.state import StateStore
from md_convert.watch import run_once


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
        watch={"folder": str(watch_dir), "settle_seconds": 1, "max_settle_wait": 10, "notify": False},
    )


@pytest.fixture
def store(settings):
    store = StateStore(settings.state_db)
    yield store
    store.close()


def test_waits_for_a_file_that_is_still_settling(settings, store):
    fresh = settings.watch_folder / "appena-arrivato.md"
    fresh.write_text("# Titolo\n\ntesto")  # mtime = adesso, sotto settle_seconds

    started = time.monotonic()
    report = run_once(settings, LLM(settings.llm), store, use_llm=False)

    assert report.converted == ["appena-arrivato.md"]
    assert report.waiting == []
    assert time.monotonic() - started >= 1  # ha davvero aspettato


def test_gives_up_after_max_settle_wait(settings, store, monkeypatch):
    """Un file riscritto di continuo non deve tenere in ostaggio la passata."""
    settings.watch["max_settle_wait"] = 2
    forever_fresh = settings.watch_folder / "in-scrittura.md"
    forever_fresh.write_text("# Titolo\n\ntesto")

    real_sleep = time.sleep

    def touch_and_sleep(seconds):
        os.utime(forever_fresh, None)  # simula la scrittura ancora in corso
        real_sleep(min(seconds, 0.5))

    monkeypatch.setattr(time, "sleep", touch_and_sleep)
    report = run_once(settings, LLM(settings.llm), store, use_llm=False)

    assert report.converted == []
    assert report.waiting == ["in-scrittura.md"]
