"""English is the source language. Machine-facing keys and paths never change."""
import functools
import json
import os
from pathlib import Path
import re


@functools.lru_cache(maxsize=1)
def language():
    code = os.getenv("VENUS_LANG")
    if not code:
        settings = Path(os.getenv("VENUS_SETTINGS_DIR", Path.home() / "Library/Application Support/Venus Engine"))
        try:
            code = (settings / "Language.txt").read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            code = "en"
    return "zh-Hans" if code.lower().startswith("zh") else "en"


@functools.lru_cache(maxsize=1)
def catalog():
    path = Path(__file__).resolve().parents[1] / "locales/zh-Hans.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}


def tr(key, *values):
    template = catalog().get(key, key) if language() == "zh-Hans" else key
    return template.format(*values) if values else template


def mentions(text, word):
    """Match either language in briefs, independent of the UI language."""
    alternate = catalog().get(word)
    if alternate and alternate in text:
        return True
    stems = {"explore": "explor", "interact": "interact", "rain": "rain",
             "gold": "gold", "snow": "snow", "moon": "moon", "forest": "forest"}
    pattern = re.escape(stems.get(word, word))
    suffix = r"[a-z]*" if word in stems else r"(?:s|ed|ing)?"
    return re.search(r"(?<![a-z])" + pattern + suffix + r"(?![a-z])", text.casefold()) is not None
