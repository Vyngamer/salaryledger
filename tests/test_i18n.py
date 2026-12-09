"""Every screen string exists in all five app languages, with the same {placeholders}, and the server pages'
own text dicts (rights.T, laws.T, safety.TEXT, evidence_pack.T, notify.T) are complete in every language."""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LANGS = ("bn", "ta", "my", "zh")
PH = re.compile(r"\{(\w+)\}")


def load(lang):
    return json.loads((ROOT / "static" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))


EN = load("en")


@pytest.mark.parametrize("lang", LANGS)
def test_every_language_has_every_key(lang):
    other = load(lang)
    en_keys, keys = set(EN) - {"_note"}, set(other) - {"_note"}
    assert en_keys - keys == set(), f"{lang} is missing keys"
    assert keys - en_keys == set(), f"{lang} has keys English does not"
    assert [k for k, v in other.items() if k != "_note" and not str(v).strip()] == []
    assert [k for k, v in EN.items() if k != "_note" and not str(v).strip()] == []


@pytest.mark.parametrize("lang", LANGS)
def test_placeholders_match(lang):
    other = load(lang)
    bad = [k for k in EN if k != "_note" and k in other
           and set(PH.findall(EN[k])) != set(PH.findall(other[k]))]
    assert bad == [], f"{lang}: placeholders differ in {bad}"


@pytest.mark.parametrize("lang", LANGS)
def test_same_key_order(lang):
    assert list(load(lang)) == list(EN)


def _same_shape(en, other, where):
    if isinstance(en, dict):
        assert isinstance(other, dict), where
        assert set(en) - set(other) == set(), f"{where}: missing {set(en) - set(other)}"
        for k in en:
            _same_shape(en[k], other[k], f"{where}.{k}")
    elif isinstance(en, (list, tuple)):
        assert isinstance(other, (list, tuple)) and len(en) == len(other), f"{where}: list length differs"
        for i, (a, b) in enumerate(zip(en, other)):
            _same_shape(a, b, f"{where}[{i}]")
    elif isinstance(en, str):
        assert isinstance(other, str), where
        assert other.strip() or not en.strip(), f"{where}: empty"
        assert set(PH.findall(en)) == set(PH.findall(other)), f"{where}: placeholders differ"


def server_dicts():
    import laws
    import rights
    import safety
    out = [("rights.T", rights.T), ("laws.T", laws.T), ("safety.TEXT", safety.TEXT), ("safety.COURSES", safety.COURSES)]
    for mod, name in (("evidence_pack", "T"), ("notify", "T"), ("contacts", "T")):
        try:
            m = __import__(mod)
        except ImportError:
            continue
        out.append((f"{mod}.{name}", getattr(m, name)))
    return out


@pytest.mark.parametrize("name,table", server_dicts(), ids=lambda x: x if isinstance(x, str) else "")
def test_server_page_dicts_complete(name, table):
    for lang in LANGS:
        assert lang in table, f"{name} has no {lang}"
        _same_shape(table["en"], table[lang], f"{name}[{lang}]")
