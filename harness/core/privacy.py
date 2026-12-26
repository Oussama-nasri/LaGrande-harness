"""Removes personal details from feedback before anything else reads it."""
import re

_EMAIL = re.compile(r"[^\s@<>]+@[^\s@<>]+\.\w+")
_PHONE = re.compile(r"(?<!\w)\+?\d(?:[\s().-]?\d){7,14}(?!\w)")
_LINK = re.compile(r"(?:https?://|www\.)\S+", re.I)


def redact(text: str) -> str:
    """Catches the common shapes, not every one: names, for example, stay."""
    text = _LINK.sub("[link]", text)
    text = _EMAIL.sub("[email]", text)
    return _PHONE.sub("[phone]", text)
