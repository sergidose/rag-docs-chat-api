"""Splits Markdown and text files into passages that make sense on their own."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

EXTENSIONS = {".md", ".markdown", ".txt"}
MAX_WORDS = 220

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_ANCHOR = re.compile(r"\s*\{\s*#[^}]*\}")
# MkDocs syntax that means nothing to a reader: file includes and block markers.
_NOISE = re.compile(r"^\s*(\{[!*].*[!*]\}|/{3,}(\s*(?P<title>.*))?)\s*$")


@dataclass(frozen=True)
class Passage:
    source: str  # path inside the documentation folder
    title: str  # headings that lead to it: "Security > OAuth2 > Scopes"
    text: str


def read_folder(folder: Path) -> list[Passage]:
    if not folder.is_dir():
        raise FileNotFoundError(f"the documentation folder does not exist: {folder}")
    found: list[Passage] = []
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix.lower() in EXTENSIONS:
            # The path and not only the name: every folder may have its own index.md.
            source = path.relative_to(folder).as_posix()
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            found += split(text, source, markdown=path.suffix.lower() != ".txt")
    if not found:
        raise ValueError(f"no .md or .txt files with text in {folder}")
    return found


def split(text: str, source: str, markdown: bool = True) -> Iterator[Passage]:
    """One passage per section, cut at paragraphs when a section is too long."""
    headings: dict[int, str] = {}
    block: list[str] = []
    fence = ""

    def flush() -> Iterator[Passage]:
        title = " > ".join(headings[level] for level in sorted(headings)) or source
        for piece in _by_paragraph("\n".join(block)):
            yield Passage(source, title, piece)
        block.clear()

    for line in text.splitlines():
        mark = _FENCE.match(line)
        if mark and not fence:
            fence = mark[1]
        elif mark and mark[1].startswith(fence) and line.strip() == mark[1]:
            fence = ""
        # A "# comment" inside a code block is not a heading.
        heading = _HEADING.match(line) if markdown and not fence else None
        noise = _NOISE.match(line) if markdown and not fence else None
        if heading:
            yield from flush()
            level = len(heading[1])
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = _ANCHOR.sub("", heading[2])
        elif noise:
            block.append((noise["title"] or "").partition("|")[2].strip())
        else:
            block.append(line)
    yield from flush()


def _by_paragraph(text: str) -> Iterator[str]:
    current: list[str] = []
    size = 0
    for paragraph in re.split(r"\n\s*\n", text):
        words = paragraph.split()
        if not words:
            continue
        if size and size + len(words) > MAX_WORDS:
            yield "\n\n".join(current)
            current, size = [], 0
        if len(words) > 2 * MAX_WORDS:  # a wall of text without paragraphs
            for start in range(0, len(words), MAX_WORDS):
                yield " ".join(words[start : start + MAX_WORDS])
            continue
        current.append(paragraph.strip("\n"))
        size += len(words)
    if current:
        yield "\n\n".join(current)
