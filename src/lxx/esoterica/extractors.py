"""Extractors registered in esoterica's "esoterica.extractors" entry-point group

An extractor does the format-specific work to convert files to text.

For format-independent transformations (e.g., line endings, blank lines)
the upstream esoterica-corpus lib handles that.
"""

from __future__ import annotations

import shutil
from html.parser import HTMLParser
from pathlib import Path
from typing import override

# Tags that end a line.
BLOCK = frozenset(
    {
        "p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr",
        "blockquote", "table", "ul", "ol", "dt", "dd", "hr", "mbp:pagebreak",
    }
)  # fmt: skip
SKIP = frozenset({"script", "style"})


class ExtractError(Exception):
    pass


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0
        self.sup = 0
        # One entry per open <a>: whether it links inside the book
        self.links: list[bool] = []

    def in_note_ref(self) -> bool:
        return self.sup > 0 and any(self.links)

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP:
            self.skip += 1
        elif tag == "sup":
            self.sup += 1
        elif tag == "a":
            self.links.append((dict(attrs).get("href") or "").startswith("#"))
        elif tag in BLOCK:
            self.out.append("\n")

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP:
            self.skip -= 1
        elif tag == "sup":
            self.sup = max(0, self.sup - 1)
        elif tag == "a":
            if self.links:
                self.links.pop()
        elif tag in BLOCK:
            self.out.append("\n")

    @override
    def handle_data(self, data: str) -> None:
        if not self.skip and not self.in_note_ref():
            self.out.append(data)


def html_to_text(html: str) -> str:
    """Character data only. Block tags break lines, and entities are decoded."""
    parser = _Text()
    parser.feed(html)
    parser.close()
    return "".join(parser.out)


class Mobi6Html:
    """A MOBI6 file to the text of its book.html."""

    def extract(self, path: Path) -> str:
        import mobi  # imported late: it configures logging on import

        tempdir, result = mobi.extract(str(path))
        try:
            relative = Path(result).relative_to(tempdir)
            if relative != Path("mobi7/book.html"):
                raise ExtractError(
                    f"expected a MOBI6 file extracting to mobi7/book.html, got {relative}"
                )
            return html_to_text(Path(result).read_text(encoding="utf-8"))
        finally:
            shutil.rmtree(tempdir, ignore_errors=True)
