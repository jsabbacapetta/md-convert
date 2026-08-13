from md_convert.llm import extract_json

PAYLOAD = '{"title": "T", "tags": ["a"], "doc_date": null}'
EXPECTED = {"title": "T", "tags": ["a"], "doc_date": None}


def test_plain_json():
    assert extract_json(PAYLOAD) == EXPECTED


def test_fenced_json():
    assert extract_json(f"```json\n{PAYLOAD}\n```") == EXPECTED


def test_json_with_chatter_around_it():
    assert extract_json(f"Ecco il risultato:\n{PAYLOAD}\nSpero sia utile.") == EXPECTED


def test_nested_braces_and_braces_inside_strings():
    raw = '{"title": "Titolo con } graffa", "meta": {"a": {"b": 1}}} coda ignorata'
    assert extract_json(raw) == {"title": "Titolo con } graffa", "meta": {"a": {"b": 1}}}


def test_escaped_quotes_do_not_end_the_string():
    raw = r'{"title": "dice \"ciao\" e continua", "tags": []}'
    assert extract_json(raw) == {"title": 'dice "ciao" e continua', "tags": []}


def test_truncated_json_is_rejected():
    assert extract_json('{"title": "T", "tags": ["a"') is None


def test_non_object_json_is_rejected():
    assert extract_json('["a", "b"]') is None
    assert extract_json("nessun json qui") is None
