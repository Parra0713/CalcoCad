"""Translations: catalogs in step with English, no visible text outside t(), languages discovered from files."""

import json
import re
import shutil
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from calco import i18n
from calco.server import app

STATIC = Path(i18n.__file__).parent / "static"
KEY = re.compile(r"^(?:app|ui)\.[a-z0-9_]+(?:\.[a-z0-9_]+)+$|^app\.name$")


def load(code: str) -> dict:
    return json.loads((i18n.LOCALES / f"{code}.json").read_text(encoding="utf-8"))


def plural_base(key: str) -> str | None:
    head, _, tail = key.rpartition(".")
    return head if tail in i18n.PLURAL_CATEGORIES else None


def known(key: str, cat: dict) -> bool:
    """A key exists as written or as a plural family (``key.one`` / ``key.other``)."""
    return key in cat or f"{key}.other" in cat


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


# ------------------------------------------------------------------------------------ catalogs
@pytest.mark.parametrize("code", [c for c in i18n.available() if c != "en"])
def test_catalog_matches_english(code):
    en, other = load("en"), load(code)
    assert "_meta" in other and other["_meta"].get("native_name")
    en_keys = set(en) - {"_meta"}
    keys = set(other) - {"_meta"}
    assert not en_keys - keys, f"{code}.json lacks {sorted(en_keys - keys)}"
    # a language may need more plural forms than English (".few", ".many"), and nothing else
    extra = {k for k in keys - en_keys if not (plural_base(k) and f"{plural_base(k)}.other" in en)}
    assert not extra, f"{code}.json has keys that English does not: {sorted(extra)}"
    for k in keys:
        ref = en.get(k) or en[f"{plural_base(k)}.other"]
        assert isinstance(other[k], str) and other[k].strip() or not ref.strip(), f"{code}:{k} is empty"
        assert i18n.params_of(other[k]) == i18n.params_of(ref), f"{code}:{k} parameters differ from English"


def test_english_meta():
    assert load("en")["_meta"] == {"name": "English", "native_name": "English"}


# ------------------------------------------------------------------------------------ interface
class _Texts(HTMLParser):
    """Collects visible text nodes and translatable attributes with what marks them."""

    VOID = {"meta", "link", "input", "br", "img", "hr", "source"}

    def __init__(self):
        super().__init__()
        self.stack: list[tuple[str, dict]] = []
        self.unmarked: list[str] = []
        self.keys: set[str] = set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        for name, value in a.items():
            if name.startswith("data-i18n"):
                self.keys.add(value)
        for attr in ("title", "placeholder", "aria-label"):
            if re.search(r"[^\W\d_]", a.get(attr) or "") and f"data-i18n-{attr}" not in a:
                self.unmarked.append(f'<{tag} {attr}="{a[attr]}">')
        if tag not in self.VOID:
            self.stack.append((tag, a))

    def handle_endtag(self, tag):
        while self.stack:
            if self.stack.pop()[0] == tag:
                break

    def handle_data(self, data):
        text = data.strip()
        if not re.search(r"[^\W\d_]", text) or not self.stack:
            return
        tag, attrs = self.stack[-1]
        if tag in ("script", "style", "output"):
            return
        if "data-i18n" in attrs or any("data-i18n-html" in a for _, a in self.stack):
            return
        self.unmarked.append(f"<{tag}> {text!r}")


def test_index_html_text_is_marked():
    p = _Texts()
    p.feed((STATIC / "index.html").read_text(encoding="utf-8"))
    assert not p.unmarked, "text without data-i18n: " + "; ".join(p.unmarked)
    en = load("en")
    missing = sorted(k for k in p.keys if not known(k, en))
    assert not missing, f"index.html uses keys missing in en.json: {missing}"


def test_app_js_keys_exist():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    used = {m for m in re.findall(r"'([a-z][a-z0-9_.]*)'", js) if KEY.match(m)}
    assert len(used) > 100
    en = load("en")
    missing = sorted(k for k in used if not known(k, en))
    assert not missing, f"app.js uses keys missing in en.json: {missing}"


def _template_text(body: str) -> str:
    """Literal part of a JS template literal: ``${...}`` expressions (with nested braces) removed."""
    out, i, depth = [], 0, 0
    while i < len(body):
        if depth == 0 and body.startswith("${", i):
            depth, i = 1, i + 2
            continue
        if depth:
            depth += {"{": 1, "}": -1}.get(body[i], 0)
        else:
            out.append(body[i])
        i += 1
    return "".join(out)


def test_app_js_has_no_literal_text():
    """Outside comments, app.js only builds visible text with t()."""
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    code = re.sub(r"(?m)^\s*//.*$|\s//\s.*$", "", code)
    code = re.sub(r"console\.\w+\([^)]*\)", "", code)  # developer messages are not shown to the user
    # quoted strings that read like a sentence (CSS class lists and identifiers are lowercase, no punctuation)
    quoted = [s for s in re.findall(r"'([^'\n]*)'", code) if not s.startswith("<")
              and re.search(r"[A-Za-z]{2,} [A-Za-z]{2,}", s) and re.search(r"[A-Z.:;!?¿¡]", s)]
    # words between the tags of HTML template literals, once expressions are gone (units are fine)
    words = []
    for body in re.findall(r"`([^`]*)`", code):
        if "<" in body:
            text = " ".join(re.findall(r">([^<]*)<", ">" + _template_text(body) + "<"))
            words += [w for w in re.findall(r"[^\W\d_]{2,}", text) if w not in ("mm", "px", "dpi")]
    assert not quoted and not words, (quoted, words)


# ------------------------------------------------------------------------------------ translation function
def test_t_params_plural_and_fallback(tmp_path, monkeypatch):
    assert i18n.t("ui.piece.holes", "en", n=1) == "1 hole"
    assert i18n.t("ui.piece.holes", "es", n=3) == "3 agujeros"
    assert i18n.t("ui.cal.chip", "es", label="X", unc="0.10") == "X · ±0.10 mm en 100 mm"
    # a language file with only some keys falls back to English for the rest
    monkeypatch.setattr(i18n, "LOCALES", tmp_path)
    shutil.copy(Path(i18n.__file__).parent / "locales" / "en.json", tmp_path / "en.json")
    (tmp_path / "yy.json").write_text(json.dumps({"_meta": {"name": "Test", "native_name": "Test"},
                                                  "ui.open_image": "Y-open"}), encoding="utf-8")
    assert i18n.t("ui.open_image", "yy") == "Y-open"
    assert i18n.t("ui.export_svg", "yy") == "Export SVG"
    assert i18n.t("ui.export_svg", "zz") == "Export SVG"
    with pytest.raises(KeyError):
        i18n.t("ui.no_such_key", "en")


def test_resolve_language():
    assert i18n.resolve("es") == "es"
    assert i18n.resolve("ES") == "es"
    assert i18n.resolve("zz") == "en"
    assert i18n.resolve(None, "es-CO,es;q=0.9,en;q=0.8") == "es"
    assert i18n.resolve(None, "fr-FR,fr;q=0.9") == "en"
    assert i18n.resolve(None, "fr;q=0.9,es;q=0.5") == "es"
    assert i18n.resolve(None, "en;q=0.4,es;q=0.8") == "es"
    assert i18n.resolve(None, None) == "en"


# ------------------------------------------------------------------------------------ API
def test_api_languages_and_catalog(client):
    r = client.get("/api/i18n").json()
    codes = [lang["code"] for lang in r["languages"]]
    assert r["default"] == "en" and codes[0] == "en" and "es" in codes
    assert {"code": "es", "name": "Spanish", "native_name": "Español"} in r["languages"]
    es = client.get("/api/i18n/es").json()
    assert es["lang"] == "es" and es["messages"]["ui.open_image"] == "Abrir imagen"
    unknown = client.get("/api/i18n/zz").json()
    assert unknown["lang"] == "en" and unknown["messages"]["ui.open_image"] == "Open image"


def test_language_added_as_a_file_appears(client):
    """Adding a language is copying a catalog: no code change."""
    path = i18n.LOCALES / "xx.json"
    cat = load("en")
    cat["_meta"] = {"name": "Test language", "native_name": "Xx"}
    cat["ui.open_image"] = "Xx open"
    try:
        path.write_text(json.dumps(cat, ensure_ascii=False), encoding="utf-8")
        langs = client.get("/api/i18n").json()["languages"]
        assert {"code": "xx", "name": "Test language", "native_name": "Xx"} in langs
        got = client.get("/api/i18n/xx").json()
        assert got["lang"] == "xx" and got["messages"]["ui.open_image"] == "Xx open"
        assert i18n.t("ui.open_image", "xx") == "Xx open"
    finally:
        path.unlink(missing_ok=True)
    assert "xx" not in i18n.available()
