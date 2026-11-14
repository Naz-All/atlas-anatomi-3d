import json

import pytest

from atlas_pipeline import wikidata


def row(item, fma, id_label=None, la_label=None):
    r = {"item": {"value": f"http://www.wikidata.org/entity/{item}"}, "fma": {"value": fma}}
    if id_label is not None:
        r["idLabel"] = {"value": id_label}
    if la_label is not None:
        r["laLabel"] = {"value": la_label}
    return r


def test_parse_keeps_lowest_q_and_drops_empty_labels():
    payload = {"results": {"bindings": [
        row("Q2000", "7088", "jantung (duplikat)"),
        row("Q1073", "7088", " jantung ", "cor"),
        row("Q5", "5018", "", "os"),
    ]}}
    assert wikidata.parse_sparql_json(payload) == {
        "FMA7088": {"id": "jantung", "la": "cor"},
        "FMA5018": {"la": "os"},
    }


def test_load_uses_cache_without_network(tmp_path, monkeypatch):
    cache = tmp_path / "labels.json"
    cache.write_text(json.dumps({"FMA1": {"id": "x"}}), encoding="utf-8")
    monkeypatch.setattr(wikidata.urllib.request, "urlopen",
                        lambda *a, **k: pytest.fail("network used"))
    assert wikidata.load_fma_labels(cache) == {"FMA1": {"id": "x"}}


def test_parse_uberon_normalises_every_spelling():
    def uberon_row(item, value, id_label):
        return {"item": {"value": f"http://www.wikidata.org/entity/{item}"}, "uberon": {"value": value},
                "idLabel": {"value": id_label}}

    payload = {"results": {"bindings": [
        uberon_row("Q9", "UBERON_0002107", "hati"),
        uberon_row("Q3", "0002048", "paru-paru"),
        uberon_row("Q4", "UBERON:0000948", "jantung"),
    ]}}
    assert wikidata.parse_sparql_json(payload, scheme="UBERON") == {
        "UBERON:0002107": {"id": "hati"}, "UBERON:0002048": {"id": "paru-paru"}, "UBERON:0000948": {"id": "jantung"},
    }


def test_load_uberon_uses_cache_without_network(tmp_path, monkeypatch):
    cache = tmp_path / "uberon.json"
    cache.write_text(json.dumps({"UBERON:0000001": {"id": "x"}}), encoding="utf-8")
    monkeypatch.setattr(wikidata.urllib.request, "urlopen", lambda *a, **k: pytest.fail("network used"))
    assert wikidata.load_uberon_labels(cache) == {"UBERON:0000001": {"id": "x"}}
