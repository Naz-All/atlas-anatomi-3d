"""Indonesian and Latin anatomy labels from Wikidata (CC0), keyed by FMA or UBERON ID.

Wikidata records the Foundational Model of Anatomy identifier as property P1402 and the UBERON identifier as P1554,
so a structure's concept joins to its Wikidata item exactly, without matching on names.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

ENDPOINT = "https://query.wikidata.org/sparql"
USER_AGENT = "atlas-anatomi-3d/0.1 (https://github.com/opallama110-alt/atlas-anatomi-3d)"

_SCHEMES = {"FMA": ("fma", "P1402"), "UBERON": ("uberon", "P1554")}
SPARQL_TEMPLATE = """
SELECT ?item ?{var} ?idLabel ?laLabel WHERE {{
  ?item wdt:{prop} ?{var} .
  OPTIONAL {{ ?item rdfs:label ?idLabel . FILTER(LANG(?idLabel) = "id") }}
  OPTIONAL {{ ?item rdfs:label ?laLabel . FILTER(LANG(?laLabel) = "la") }}
}}
"""
SPARQL = SPARQL_TEMPLATE.format(var="fma", prop="P1402")

_Q = re.compile(r"Q(\d+)$")
_DIGITS = re.compile(r"(\d+)")


def _value(binding: dict, key: str) -> str:
    return binding.get(key, {}).get("value", "").strip()


def _key(scheme: str, digits: str) -> str:
    return "FMA" + digits if scheme == "FMA" else "UBERON:" + digits.zfill(7)


def parse_sparql_json(payload: dict, scheme: str = "FMA") -> dict[str, dict[str, str]]:
    var = _SCHEMES[scheme][0]
    best: dict[str, tuple[int, dict[str, str]]] = {}
    for binding in payload.get("results", {}).get("bindings", []):
        q_match = _Q.search(_value(binding, "item"))
        id_match = _DIGITS.search(_value(binding, var))
        if not q_match or not id_match:
            continue
        key = _key(scheme, id_match.group(1))
        q_number = int(q_match.group(1))
        labels = {lang: text for lang, text in (("id", _value(binding, "idLabel")), ("la", _value(binding, "laLabel")))
                  if text}
        if key not in best or q_number < best[key][0]:
            best[key] = (q_number, labels)
    return {key: labels for key, (_, labels) in best.items() if labels}


def fetch_sparql(scheme: str = "FMA") -> dict:
    var, prop = _SCHEMES[scheme]
    url = ENDPOINT + "?" + urllib.parse.urlencode({"query": SPARQL_TEMPLATE.format(var=var, prop=prop)})
    request = urllib.request.Request(url, headers={
        "Accept": "application/sparql-results+json",
        "User-Agent": USER_AGENT,
    })
    with urllib.request.urlopen(request, timeout=300) as response:
        return json.loads(response.read().decode("utf-8"))


def _load_labels(cache: Path, refresh: bool, scheme: str) -> dict[str, dict[str, str]]:
    if cache.exists() and not refresh:
        return json.loads(cache.read_text(encoding="utf-8"))
    labels = parse_sparql_json(fetch_sparql(scheme), scheme)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(labels, ensure_ascii=False, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    return labels


def load_fma_labels(cache: Path, refresh: bool = False) -> dict[str, dict[str, str]]:
    return _load_labels(cache, refresh, "FMA")


def load_uberon_labels(cache: Path, refresh: bool = False) -> dict[str, dict[str, str]]:
    return _load_labels(cache, refresh, "UBERON")
