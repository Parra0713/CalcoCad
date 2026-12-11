"""Translations for everything the user sees.

Catalogs live in ``locales/<code>.json``: flat dotted keys (``ui.open_image``, ``calib.log.no_dpi``) with
``{name}`` parameters, plus a ``_meta`` entry with the language's names for the selector. A language is
available as soon as its file exists; adding one never needs a code change.

English (``en``) is the reference and the fallback: a key missing in another language falls back to
English. A key missing in English is a bug. With ``STRICT`` on (the test suite turns it on) it raises;
otherwise the user sees the bare key instead of an error.

Plurals: a key can be split into ``<key>.one`` / ``<key>.other`` (and any other CLDR category the language
needs, such as ``.few``); pass the count as ``n``. The backend picks ``one`` for n == 1 and ``other``
otherwise; the frontend uses ``Intl.PluralRules`` with the full set of categories.
"""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

LOCALES = Path(__file__).parent / "locales"
DEFAULT = "en"
STRICT = False
PLURAL_CATEGORIES = ("zero", "one", "two", "few", "many", "other")
PARAM = re.compile(r"\{(\w+)\}")

log = logging.getLogger(__name__)
_cache: dict[str, tuple[float, dict]] = {}


def _read(code: str) -> dict:
    path = LOCALES / f"{code}.json"
    mtime = path.stat().st_mtime
    hit = _cache.get(code)
    if hit is None or hit[0] != mtime:
        hit = (mtime, json.loads(path.read_text(encoding="utf-8")))
        _cache[code] = hit
    return hit[1]


def available() -> list[str]:
    """Language codes, discovered from the files in ``locales/`` (English first)."""
    codes = sorted(p.stem for p in LOCALES.glob("*.json"))
    return sorted(codes, key=lambda c: c != DEFAULT)


def languages() -> list[dict]:
    out = []
    for code in available():
        meta = _read(code).get("_meta", {})
        out.append({"code": code, "name": meta.get("name", code), "native_name": meta.get("native_name", code)})
    return out


def resolve(lang: str | None = None, accept_language: str | None = None) -> str:
    """Pick an available language from an explicit code or an ``Accept-Language`` header; English otherwise."""
    codes = available()
    candidates = []
    if lang:
        candidates.append((2.0, lang))
    for i, part in enumerate((accept_language or "").split(",")):
        tag, _, q = part.strip().partition(";q=")
        if tag:
            try:
                weight = float(q) if q else 1.0
            except ValueError:
                weight = 0.0
            candidates.append((weight - i * 1e-6, tag))
    for _, tag in sorted(candidates, key=lambda c: -c[0]):
        tag = tag.strip().lower().replace("_", "-")
        for c in (tag, tag.split("-")[0]):
            if c in codes:
                return c
    return DEFAULT


def catalog(lang: str) -> dict:
    """Full catalog for ``lang`` with English filling any missing key (what the frontend loads)."""
    lang = resolve(lang)
    merged = dict(_read(DEFAULT))
    if lang != DEFAULT:
        merged.update(_read(lang))
    return merged


def _lookup(cat: dict, key: str, n) -> str | None:
    if key in cat:
        return cat[key]
    if n is not None:
        try:
            category = "one" if float(n) == 1 else "other"
        except (TypeError, ValueError):
            category = "other"
        return cat.get(f"{key}.{category}", cat.get(f"{key}.other"))
    return None


def t(key: str, lang: str = DEFAULT, **params) -> str:
    """Translate ``key`` into ``lang`` and fill its ``{parameters}``."""
    lang = lang if lang in available() else DEFAULT
    text = _lookup(_read(lang), key, params.get("n"))
    if text is None and lang != DEFAULT:
        text = _lookup(_read(DEFAULT), key, params.get("n"))
    if text is None:
        if STRICT:
            raise KeyError(f"missing translation key: {key}")
        log.warning("missing translation key: %s", key)
        return key
    return PARAM.sub(lambda m: str(params[m.group(1)]) if m.group(1) in params else m.group(0), text)


def params_of(text: str) -> set[str]:
    return set(PARAM.findall(text))


# ------------------------------------------------------------------------------------ deferred messages
@dataclass(frozen=True, eq=True)
class Msg:
    """A message kept as key + parameters and translated only when it is serialized.

    The pipeline stores these (reasons, warnings, calibration log); ``server.state()``, the report and the
    template PDF translate them for the language of the request, so switching language recomputes nothing.
    Parameters are plain values (numbers already formatted as text) or other ``Msg``.
    """

    key: str
    params: tuple = ()

    def render(self, lang: str = DEFAULT) -> str:
        return t(self.key, lang, **{k: localize(v, lang) for k, v in self.params})

    def __str__(self) -> str:
        return self.render(DEFAULT)


def msg(key: str, **params) -> Msg:
    return Msg(key, tuple(sorted(params.items())))


def localize(obj, lang: str = DEFAULT):
    """Translate every ``Msg`` inside dicts, lists and tuples; everything else is returned unchanged."""
    if isinstance(obj, Msg):
        return obj.render(lang)
    if isinstance(obj, dict):
        return {k: localize(v, lang) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [localize(v, lang) for v in obj]
    return obj


class UserError(ValueError):
    """An error meant for the user: carries a ``Msg`` the server translates."""

    def __init__(self, message: Msg):
        super().__init__(str(message))
        self.message = message


# ------------------------------------------------------------------------------------ request language
_current: ContextVar[str] = ContextVar("calco_lang", default=DEFAULT)


def current() -> str:
    """Language of the request being served (set by the server's middleware)."""
    return _current.get()


def set_current(lang: str):
    return _current.set(lang)
