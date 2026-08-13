"""L'immagine-documento non va descritta due volte ne' resa due volte."""

from md_convert.assets import Asset, describe_all
from md_convert.converters.image import _mostly_contained
from md_convert.llm import LLM
from md_convert.mdclean import replace_images


class _CountingLLM(LLM):
    def __init__(self):
        self.calls = 0

    @property
    def usable(self) -> bool:
        return True

    def vision(self, prompt, images, **kw):
        self.calls += 1
        return "descrizione"


def test_source_image_is_not_described_again():
    source = Asset(rel_path="assets/foto.png", data=b"x", width=900, height=900,
                   is_source=True, description="gia' descritta dal converter")
    embedded = Asset(rel_path="assets/fig.png", data=b"y", width=900, height=900)
    llm = _CountingLLM()

    described = describe_all([source, embedded], llm, {"describe": True}, context="c")

    assert described == 1
    assert llm.calls == 1
    assert source.description == "gia' descritta dal converter"


def test_source_image_reference_is_dropped_from_the_ingestion_note():
    source = Asset(rel_path="assets/foto.png", data=b"x", is_source=True, description="d")
    out = replace_images("corpo\n\n![](assets/foto.png)", [source])
    assert "Immagine" not in out
    assert out.strip() == "corpo"


def test_mostly_contained_detects_redundant_ocr():
    description = "Schema delle fasi: Connessioni, Concetti, Pratica concreta, Conclusioni."
    assert _mostly_contained("Connessioni Concetti Pratica concreta Conclusioni", description)
    assert not _mostly_contained("Tabella prezzi listino 2026 sconti riservati rivenditori", description)


def test_mostly_contained_without_description():
    assert not _mostly_contained("qualsiasi testo", "")
