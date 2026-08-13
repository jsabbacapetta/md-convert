from datetime import datetime

from md_convert.vault import allocate_path, build_note, render_frontmatter


def test_topics_are_wikilinks_on_a_single_line():
    """kb-pipeline estrae i wikilink dal frontmatter riga per riga: se `topics`
    finisse in stile block, gli archi verso i temi non nascerebbero."""
    fm = render_frontmatter({"title": "T", "topics": ["Tema uno", "Tema due"], "tags": ["a", "b"]})
    topics_line = next(l for l in fm.splitlines() if l.startswith("topics:"))
    assert topics_line == 'topics: ["[[Tema uno]]", "[[Tema due]]"]'
    assert next(l for l in fm.splitlines() if l.startswith("tags:")) == "tags: [a, b]"


def test_values_with_colon_are_quoted():
    fm = render_frontmatter({"title": "Titolo: sottotitolo", "source": "/tmp/a b.pdf"})
    assert 'title: "Titolo: sottotitolo"' in fm


def test_empty_values_are_omitted():
    fm = render_frontmatter({"title": "T", "author": None, "tags": [], "url": ""})
    assert "author" not in fm and "tags" not in fm and "url" not in fm


def test_canonical_keys_come_first():
    fm = render_frontmatter({"converter": "docling", "title": "T", "type": "pdf"})
    keys = [l.split(":")[0] for l in fm.splitlines() if ":" in l]
    assert keys.index("title") < keys.index("type") < keys.index("converter")


def test_allocate_path_uses_zettel_id_and_avoids_collisions(tmp_path):
    when = datetime(2026, 8, 13, 14, 30)
    first = allocate_path(tmp_path, "Titolo", when)
    assert first.name == "202608131430 Titolo.md"
    first.write_text("x")
    second = allocate_path(tmp_path, "Titolo", when)
    assert second.name == "202608131431 Titolo.md"


def test_build_note_places_abstract_before_body():
    note = build_note(title="T", meta={"title": "T"}, abstract="Sintesi.", body="## S\n\ncorpo",
                      warnings=["attenzione"])
    assert note.index("Sintesi.") < note.index("## S")
    assert note.startswith("---")
    assert "[!warning]" in note
