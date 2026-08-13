"""End-to-end senza rete: conversione, doppio output, idempotenza."""

from __future__ import annotations

import pytest

from md_convert.config import LLMConfig, Paths, Settings
from md_convert.llm import LLM
from md_convert.pipeline import Options, iter_sources, process
from md_convert.state import StateStore


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        paths=Paths(out_dir=tmp_path / "out", vault_path=tmp_path / "vault", vault_folder="01 - Inbox"),
        llm=LLMConfig(enabled=False, base_url="", text_model="", vision_model="", hard_model="",
                      timeout_s=10, max_retries=1, api_key=None),
        state_db=tmp_path / "state.db",
        ocr={}, images={}, slides={}, audio={}, markdown={"max_chars": 2400}, enrich={},
    )


@pytest.fixture
def store(settings) -> StateStore:
    store = StateStore(settings.state_db)
    yield store
    store.close()


def _process(source, settings, store, **kw):
    return process(source, settings, LLM(settings.llm), store, Options(use_llm=False, **kw))


def test_markdown_roundtrip_writes_both_outputs(tmp_path, settings, store):
    source = tmp_path / "appunti.md"
    source.write_text("# Metodologia\n\nUn paragrafo di prova.\n")

    outcome = _process(source, settings, store)

    assert outcome.status == "converted"
    assert outcome.out_path.exists()
    note = outcome.vault_path.read_text()
    assert outcome.vault_path.parent.name == "01 - Inbox"
    assert outcome.vault_path.name.startswith("2")  # prefisso Zettel
    assert "title: Metodologia" in note
    assert "source_hash: sha256:" in note
    assert "Un paragrafo di prova." in note


def test_second_run_is_skipped_unless_forced(tmp_path, settings, store):
    source = tmp_path / "appunti.md"
    source.write_text("# Titolo\n\ntesto\n")

    assert _process(source, settings, store).status == "converted"
    assert _process(source, settings, store).status == "skipped"
    assert _process(source, settings, store, force=True).status == "converted"


def test_edited_source_is_converted_again(tmp_path, settings, store):
    source = tmp_path / "appunti.md"
    source.write_text("# Titolo\n\ntesto\n")
    _process(source, settings, store)
    source.write_text("# Titolo\n\ntesto modificato\n")
    assert _process(source, settings, store).status == "converted"


def test_no_vault_leaves_the_vault_untouched(tmp_path, settings, store):
    source = tmp_path / "appunti.md"
    source.write_text("# Titolo\n\ntesto\n")
    outcome = _process(source, settings, store, write_vault=False)
    assert outcome.vault_path is None
    assert not settings.paths.vault_inbox.exists()


def test_csv_becomes_a_markdown_table(tmp_path, settings, store):
    source = tmp_path / "dati.csv"
    source.write_text("nome,ruolo\nAnna,PM\nLuca,Dev\n")
    note = _process(source, settings, store).vault_path.read_text()
    assert "| nome | ruolo |" in note
    assert "| Anna | PM |" in note


def test_unsupported_binary_file_fails_cleanly(tmp_path, settings, store):
    source = tmp_path / "strano.sketch"
    source.write_bytes(b"\xff\xfe\x80\x81binario")
    outcome = _process(source, settings, store)
    assert outcome.status == "failed"
    assert "non supportata" in outcome.message


def test_iter_sources_filters_and_recurses(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.md").write_text("x")
    (tmp_path / "sub" / "b.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / ".DS_Store").write_text("x")
    (tmp_path / "c.sketch").write_text("x")

    flat = iter_sources([str(tmp_path)], recursive=False)
    deep = iter_sources([str(tmp_path)], recursive=True)

    assert [p.name for p in flat] == ["a.md"]
    assert sorted(p.name for p in deep) == ["a.md", "b.pdf"]
    assert iter_sources(["https://example.com/x"], recursive=False) == ["https://example.com/x"]


def test_same_stem_different_extension_gets_its_own_folder(tmp_path, settings, store):
    (tmp_path / "doc.md").write_text("# Uno\n\ntesto")
    (tmp_path / "doc.csv").write_text("a,b\n1,2\n")
    first = _process(tmp_path / "doc.md", settings, store)
    second = _process(tmp_path / "doc.csv", settings, store)
    assert first.out_path.parent != second.out_path.parent
