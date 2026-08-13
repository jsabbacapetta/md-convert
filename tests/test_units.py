from pathlib import Path

from md_convert.assets import Asset, dedupe, filter_significant
from md_convert.converters.base import detect_lang
from md_convert.enrich import _normalize_tags, _snap_topics
from md_convert.router import should_skip, supported
from md_convert.util import humanize_filename, leading_h1, safe_title, slugify


def test_safe_title_strips_characters_that_break_wikilinks():
    assert safe_title("Report [2026] #finale | v2") == "Report 2026 finale v2"


def test_slugify():
    assert slugify("Perché così? Un'analisi") == "perche-cosi-unanalisi"


def test_humanize_filename_drops_existing_zettel_id():
    assert humanize_filename(Path("202608131430 nota di lavoro.pdf")) == "Nota di lavoro"


def test_leading_h1_only_at_the_top():
    assert leading_h1("# Titolo\n\ntesto") == "Titolo"
    assert leading_h1("testo\n\n# Titolo") is None
    assert leading_h1("## Capitolo 1\n\ntesto") is None


def test_detect_lang():
    assert detect_lang("Il modello che sposta il carico di lavoro non e' per tutti") == "it"
    assert detect_lang("The model that shifts the workload is not for everyone") == "en"


def test_filter_significant_marks_small_and_repeated_images():
    small = Asset(rel_path="a.png", data=b"a", width=40, height=40)
    logo = [Asset(rel_path=f"l{i}.png", data=b"logo", width=400, height=400, page=i) for i in range(10)]
    good = Asset(rel_path="g.png", data=b"g", width=800, height=600)
    out = filter_significant([small, *logo, good], {}, page_count=10)
    assert not out[0].significant
    assert not out[1].significant  # stesso digest su 10 pagine
    assert out[-1].significant


def test_dedupe_points_duplicates_to_the_first_copy():
    a = Asset(rel_path="a.png", data=b"same", width=300, height=300)
    b = Asset(rel_path="b.png", data=b"same", width=300, height=300)
    out = dedupe([a, b])
    assert len(out) == 1
    assert b.rel_path == "a.png"


def test_snap_topics_reuses_existing_note_titles():
    known = ("Apprendimento esperienziale", "Facilitazione")
    assert _snap_topics(["Apprendimento esperenziale"], known, 0.85) == ["Apprendimento esperienziale"]
    assert _snap_topics(["Tema nuovo"], known, 0.85) == ["Tema nuovo"]


def test_normalize_tags():
    assert _normalize_tags(["#TBR", "Design Didattico", "tbr"]) == ["tbr", "design-didattico"]


def test_router_supported_and_skip():
    assert supported(Path("a.pdf")) and supported(Path("a.MP4")) and supported(Path("a.eml"))
    assert not supported(Path("a.sketch"))
    assert should_skip(Path(".DS_Store")) and should_skip(Path("nota.md.icloud"))
