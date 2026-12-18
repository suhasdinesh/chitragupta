"""The little Markdown the engine writes (summaries and transcripts) as Pango markup for GTK labels and text views:
headings, bullets, **bold**, *italic* and `code`. Everything else is escaped and shown as written."""

import re
from html import escape

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BULLET = re.compile(r"^(\s*)[-*]\s+(.*)$")
_INLINE = (
    (re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*"), r"<b>\1</b>"),
    (re.compile(r"(?<![\w*])\*(?=\S)([^*]+?)(?<=\S)\*(?![\w*])"), r"<i>\1</i>"),
    (re.compile(r"`([^`]+)`"), r"<tt>\1</tt>"),
)


def _inline(text: str) -> str:
    out = escape(text, quote=False)
    for pattern, replacement in _INLINE:
        out = pattern.sub(replacement, out)
    return out


def _line(line: str) -> str:
    if heading := _HEADING.match(line):
        size = "large" if len(heading.group(1)) <= 2 else "medium"
        return f"<span size='{size}' weight='bold'>{_inline(heading.group(2))}</span>"
    if bullet := _BULLET.match(line):
        return f"{bullet.group(1)}• {_inline(bullet.group(2))}"
    return _inline(line)


def to_pango(text: str) -> str:
    return "\n".join(_line(line) for line in text.split("\n"))
