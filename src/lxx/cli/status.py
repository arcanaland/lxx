"""The status lines for the build"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from rich.text import Text

from lxx.decks.build import Built
from lxx.decks.plan import summarize_deck
from lxx.decks.progress import Phase, Step
from lxx.recipes.build import AssembleDeck
from lxx.recipes.encoding import Encoding, PngEncoding, WebpEncoding
from lxx.recipes.load import LoadedRecipe

VERB_WIDTH: Final = 8
_WHAT: Final = 18
_DETAIL: Final = 44

DOING_VERBS: Final[dict[Phase, str]] = {
    "indexing": "Indexing",
    "writing": "Writing",
    "packing": "Packing",
}
_DONE_VERBS: Final[dict[Phase, str]] = {
    "indexing": "Indexed",
    "writing": "Wrote",
    "packing": "Packed",
}

_MIB: Final = 1 << 20
_UNITS: Final[dict[Phase, str]] = {
    "indexing": "files",
    "writing": "images",
    "packing": "MiB",
}


def status_line(verb: str, what: str, detail: str = "", elapsed: str = "") -> str:
    """One aligned line"""
    line = f"{verb:>{VERB_WIDTH}} {what}"
    if detail or elapsed:
        line = f"{line:<{VERB_WIDTH + 1 + _WHAT}} {detail}"

    if elapsed:
        line = f"{line:<{VERB_WIDTH + 2 + _WHAT + _DETAIL}} {elapsed:>6}"

    return line.rstrip()


def styled_status(line: str) -> Text:
    """A status line with its verb bold."""
    text = Text(line)
    text.stylize("bold green", 0, VERB_WIDTH)
    return text


def phase_details(loaded: LoadedRecipe, override: Encoding | None) -> dict[Phase, str]:
    slug = loaded.recipe.output.slug
    out: dict[Phase, str] = {"packing": f"{slug}.tarotdeck"}
    summary = summarize_deck(loaded, override)

    if summary is not None:
        heights = " ".join(f"h{h}" for h in summary.heights)
        encoding = _encoding_label(summary.encoding)
        out["writing"] = f"{summary.entries} entries × {heights}, {encoding}"

    return out


def widest_label(loaded: LoadedRecipe) -> int:
    """The longest entry label a deck build shows, or 0 if its build isn't a deck"""
    method = loaded.recipe.build

    if not isinstance(method, AssembleDeck):
        return 0

    entries = (e for s in method.images for e in loaded.cards[s.input].entries())
    return max((len(entry.label) for entry in entries), default=0)


def _encoding_label(encoding: Encoding) -> str:
    match encoding:
        case PngEncoding():
            return f"png level {encoding.level}"
        case WebpEncoding(lossless=True):
            return "webp lossless"
        case WebpEncoding():
            return f"webp q{encoding.quality}"


def built_line(built: Built, out: Path) -> str:
    """On successful build"""
    backs = "1 back" if built.backs == 1 else f"{built.backs} backs"
    cards = "1 card" if built.cards == 1 else f"{built.cards} cards"
    return status_line(
        "Built", built.slug, f"{cards}, {backs}  →  {out.as_posix().rstrip('/')}/"
    )


def _amount(phase: Phase, n: int) -> str:
    return f"{n / _MIB:.1f}" if _UNITS[phase] == "MiB" else str(n)


def count_text(step: Step) -> str:
    """How far a phase is (e.g., 3/10 files)"""
    done, total = _amount(step.phase, step.done), _amount(step.phase, step.total)
    return f"{done}/{total} {_UNITS[step.phase]}"


def total_text(step: Step) -> str:
    """How much many items a phase has"""
    return f"{_amount(step.phase, step.total)} {_UNITS[step.phase]}"


def finished_line(step: Step, details: dict[Phase, str], seconds: float) -> str:
    """The line that replaces a phase's progress when it ends"""
    return status_line(
        _DONE_VERBS[step.phase],
        total_text(step),
        details.get(step.phase, ""),
        _elapsed(seconds),
    )


def _elapsed(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f}s"

    minutes, rest = divmod(round(seconds), 60)

    return f"{minutes}m {rest:02d}s"
