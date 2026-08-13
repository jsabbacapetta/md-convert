from md_convert.assets import Asset
from md_convert.mdclean import (
    normalize_headings,
    replace_images,
    rewrap,
    split_long_paragraphs,
    split_long_tables,
    strip_page_numbers,
    strip_repeated_lines,
    unescape_entities,
)


def test_split_long_tables_repeats_header():
    rows = "\n".join(f"| riga {i} | valore {i} molto lungo per gonfiare la tabella |" for i in range(60))
    md = "| Nome | Valore |\n| --- | --- |\n" + rows
    out = split_long_tables(md, max_chars=600)
    assert out.count("| Nome | Valore |") > 1
    assert "parte 1 di" in out
    for part in out.split("*Tabella")[1:]:
        assert len(part) <= 700  # header ripetuto incluso


def test_split_long_tables_leaves_short_tables():
    md = "| A | B |\n| --- | --- |\n| 1 | 2 |"
    assert split_long_tables(md, max_chars=2400) == md


def test_split_long_paragraphs_cuts_between_sentences():
    paragraph = " ".join(f"Questa e' la frase numero {i} del paragrafo." for i in range(80))
    out = split_long_paragraphs(paragraph, max_chars=500)
    blocks = out.split("\n\n")
    assert len(blocks) > 1
    assert all(len(b) <= 560 for b in blocks)
    assert all(b.rstrip().endswith(".") for b in blocks)


def test_split_long_paragraphs_skips_tables_and_code():
    md = "| " + "x" * 3000 + " |"
    assert split_long_paragraphs(md, max_chars=100) == md


def test_rewrap_joins_hard_wrapped_lines():
    text = "Il modello sposta il carico cognitivo\ndal formatore al partecipante.\nOgni unita' si progetta."
    assert rewrap(text) == "Il modello sposta il carico cognitivo dal formatore al partecipante.\nOgni unita' si progetta."


def test_rewrap_reattaches_hyphenated_words():
    assert rewrap("parteci-\npante attivo") == "partecipante attivo"


def test_rewrap_preserves_lists_and_headings():
    text = "## Titolo\n- primo punto\n- secondo punto"
    assert rewrap(text) == text


def test_strip_repeated_lines_removes_boilerplate():
    pages = [f"Manuale interno 2026\nContenuto della pagina {i}.\npag. {i}" for i in range(1, 6)]
    out = strip_repeated_lines(pages)
    assert all("Manuale interno 2026" not in p for p in out)
    assert "Contenuto della pagina 3." in out[2]


def test_strip_repeated_lines_keeps_repeated_prose():
    """Una frase vera ripetuta su ogni pagina non e' un pie' di pagina."""
    sentence = "Il presente documento e' riservato ai partecipanti del corso."
    pages = [f"{sentence}\nCorpo {i}." for i in range(1, 6)]
    assert all(sentence in p for p in strip_repeated_lines(pages))


def test_strip_page_numbers():
    assert strip_page_numbers("testo\n12\naltro\npag. 3\n").strip().splitlines() == ["testo", "", "altro"]


def test_unescape_entities_outside_code():
    md = "a &gt; b e `x &gt; y`\n\n```\nz &amp; w\n```"
    out = unescape_entities(md)
    assert "a > b" in out
    assert "`x &gt; y`" in out
    assert "z &amp; w" in out


def test_normalize_headings_removes_duplicate_title_and_levels():
    md = "### Titolo\n\n##### Sezione\n\n####### non un heading"
    out = normalize_headings(md, "Titolo")
    assert "Titolo" not in out.splitlines()[0]
    assert out.strip().startswith("## Sezione")
    assert "####### non un heading" in out  # 7 cancelletti non sono un heading


def test_normalize_headings_ignores_the_title_level_when_rescaling():
    """Il titolo viene riemesso dal renderer: le sezioni non devono scivolare giu'."""
    out = normalize_headings("# Titolo\n\n## Sezione\n\n### Sotto", "Titolo")
    assert "## Sezione" in out and "### Sotto" in out


def test_normalize_headings_keeps_hierarchy_contiguous():
    out = normalize_headings("## A\n\n#### B\n\n###### C", "Altro titolo")
    assert "## A" in out and "### B" in out and "#### C" in out


def test_strip_leading_title_removes_the_repeated_heading():
    from md_convert.mdclean import strip_leading_title

    assert strip_leading_title("Il problema\n- punto uno", "Il problema") == "- punto uno"
    assert strip_leading_title("## Il problema\n\n- punto uno", "Il problema") == "- punto uno"
    assert strip_leading_title("Altro testo\n- punto", "Il problema") == "Altro testo\n- punto"


def test_replace_images_uses_description():
    asset = Asset(rel_path="assets/a.png", data=b"x", description="Grafico della crescita")
    out = replace_images("prima\n\n![](assets/a.png)\n\ndopo", [asset])
    assert "> **Immagine.** Grafico della crescita" in out
    assert "![](" not in out


def test_replace_images_drops_decorative():
    asset = Asset(rel_path="assets/logo.png", data=b"x", significant=False)
    out = replace_images("![](assets/logo.png)", [asset])
    assert out.strip() == ""
