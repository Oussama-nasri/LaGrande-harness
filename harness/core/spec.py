"""Checks on what the triage model returns. Its output is as untrusted as the
feedback it read, so nothing here takes its word for anything."""
import hashlib
import re
import unicodedata

CATEGORIES = ("bug", "feature", "balance", "translation", "praise", "other")
RISKS = ("low", "medium", "high")
AREAS = ("client_ui", "translations", "sounds", "docs", "engine", "saves", "server", "ai", "player_data", "infra")
#: With its heading and links, a spec must fit one Telegram message (4,096).
MAX_SPEC_CHARS = 3400
#: This many of the player's words in a row count as quoting them.
QUOTE_WORDS = 7

_TRIAGE_KEYS = {"category", "language", "duplicate_of", "risk", "flaggable", "spec"}
_SPEC_KEYS = {"title", "problem", "change", "pass_criteria", "fail_criteria", "areas"}


#: Visible marks that models like to use, and their plain form.
_TYPOGRAPHY = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                             "\u2010": "-", "\u2011": "-",
                             "\u2026": "...", "\u00d7": "x", "\u2265": ">=", "\u2264": "<="})


class BadTriage(ValueError):
    """The model's answer cannot be used. The message never quotes it."""


def _text(value, name: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BadTriage(f"{name} is not text")
    if len(value) > limit:
        raise BadTriage(f"{name} is longer than {limit} characters")
    # What the owner reads must be exactly what the builder reads. Specs are in
    # English, so only plain keyboard characters pass: no invisible ones, no
    # lookalikes from other alphabets, no line or direction tricks.
    value = value.translate(_TYPOGRAPHY)
    if not re.fullmatch(r"[ -~]+", value):
        raise BadTriage(f"{name} contains characters that are not plain English text")
    if re.search(r"https?:|www\.", value, re.I):
        raise BadTriage(f"{name} contains a link")
    return value.strip()


def _list(value, name: str) -> list[str]:
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        raise BadTriage(f"{name} needs 1 to 8 items")
    return [_text(v, name, 300) for v in value]


def _words(text: str) -> list[str]:
    # Without accents: a spec has none, so "telephone" must match "téléphone".
    letters = (c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.findall(r"\w+", "".join(letters).casefold())


def quotes(text: str, source: str) -> bool:
    """True if `text` repeats a run of words from `source`."""
    a, b = _words(text), _words(source)
    runs = {tuple(b[i:i + QUOTE_WORDS]) for i in range(len(b) - QUOTE_WORDS + 1)}
    return any(tuple(a[i:i + QUOTE_WORDS]) in runs for i in range(len(a) - QUOTE_WORDS + 1))


def check_triage(raw, feedback: str, known_ids: set[str]) -> dict:
    """Returns a clean copy of the model's answer, or raises BadTriage."""
    if not isinstance(raw, dict) or set(raw) != _TRIAGE_KEYS:
        raise BadTriage("the answer has the wrong fields")
    if raw["category"] not in CATEGORIES or raw["risk"] not in RISKS:
        raise BadTriage("unknown category or risk")
    if not isinstance(raw["language"], str) or not re.fullmatch(r"[a-z]{2}", raw["language"]):
        raise BadTriage("unknown language")
    if not isinstance(raw["flaggable"], bool):
        raise BadTriage("flaggable is not yes or no")
    if raw["duplicate_of"] is not None and raw["duplicate_of"] not in known_ids:
        raise BadTriage("it is called a duplicate of a request that does not exist")
    out = {k: raw[k] for k in _TRIAGE_KEYS}
    spec = raw["spec"]
    if spec is None:
        return out
    if not isinstance(spec, dict) or set(spec) != _SPEC_KEYS:
        raise BadTriage("the spec has the wrong fields")
    areas = spec["areas"]
    if not isinstance(areas, list) or not areas or any(a not in AREAS for a in areas):
        raise BadTriage("the spec names an unknown area")
    out["spec"] = {
        "title": _text(spec["title"], "title", 80),
        "problem": _text(spec["problem"], "problem", 600),
        "change": _text(spec["change"], "change", 1200),
        "pass_criteria": _list(spec["pass_criteria"], "pass_criteria"),
        "fail_criteria": _list(spec["fail_criteria"], "fail_criteria"),
        "areas": sorted(set(areas)),
    }
    text = render(out["spec"])
    if len(text) > MAX_SPEC_CHARS:
        raise BadTriage("the spec does not fit one phone message")
    # Specs and pull requests are public. The player's words are not.
    if quotes(text, feedback):
        raise BadTriage("the spec repeats the player's own words")
    return out


def render(spec: dict) -> str:
    """The one text that the owner approves and the builder receives."""
    def bullets(items):
        return "\n".join(f"- {i}" for i in items)
    return (
        f"{spec['title']}\n\nProblem: {spec['problem']}\n\nChange: {spec['change']}\n\n"
        f"Passes if:\n{bullets(spec['pass_criteria'])}\n\nFails if:\n{bullets(spec['fail_criteria'])}\n\n"
        f"Areas: {', '.join(spec['areas'])}"
    )


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
