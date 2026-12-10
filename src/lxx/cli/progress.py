"""How a build's progress is shown: live on a terminal, as lines in a log"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Final, Self

from rich.console import Console
from rich.progress import BarColumn, Progress, TaskID, TextColumn, TimeElapsedColumn

from lxx.cli.status import (
    DOING_VERBS,
    VERB_WIDTH,
    built_line,
    count_text,
    finished_line,
    status_line,
    styled_status,
    total_text,
)
from lxx.decks.build import Built
from lxx.decks.progress import Phase, Step

HEARTBEAT: Final = 10.0
"""Seconds between plain progress lines within one phase"""


def print_plain(console: Console, line: str) -> None:
    """Print a line as it is, unstyled"""
    # A key path such as [build.deck] would be read as Rich markup
    console.print(line, markup=False, highlight=False, soft_wrap=True)


type BuildProgress = LiveProgress | LogProgress | SilentProgress


def pick_progress(
    console: Console, details: dict[Phase, str], clock: Callable[[], float], *, quiet: bool
) -> BuildProgress:
    """How a build shows its progress and its summary on `console`"""
    if quiet:
        return SilentProgress()
    if console.is_terminal:
        return LiveProgress(console, details, clock)
    return LogProgress(console, details, clock)


class SilentProgress:
    """--quiet: no progress and no summary"""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        pass

    def step(self, step: Step) -> None:
        pass

    def finished(self, built: Built, out: Path) -> None:
        pass


class LiveProgress:
    """A terminal: a bar while a phase runs, replaced by its status line when it ends"""

    def __init__(
        self, console: Console, details: dict[Phase, str], clock: Callable[[], float]
    ) -> None:
        self._console, self._details, self._clock = console, details, clock
        self._progress = Progress(
            TextColumn("{task.description}"),
            BarColumn(bar_width=30),
            TextColumn("{task.fields[count]}"),
            TimeElapsedColumn(),
            console=console,
            transient=True,
        )
        self._task: TaskID | None = None
        self._started = 0.0

    def __enter__(self) -> Self:
        self._progress.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._progress.stop()

    def step(self, step: Step) -> None:
        if self._task is None:
            self._task = self._progress.add_task("", count="")
            self._started = self._clock()
        verb = f"{DOING_VERBS[step.phase]:>{VERB_WIDTH}}"
        self._progress.update(
            self._task,
            description=f"{verb} {step.label}" if step.label else verb,
            completed=step.done,
            total=step.total or None,
            count=count_text(step),
            # An entry's label is shown as it's written, not only when the display next redraws
            refresh=bool(step.label),
        )
        if step.done >= step.total:
            self._progress.remove_task(self._task)
            self._task = None
            line = finished_line(step, self._details, self._clock() - self._started)
            self._console.print(styled_status(line), soft_wrap=True)

    def finished(self, built: Built, out: Path) -> None:
        self._console.print()
        self._console.print(styled_status(built_line(built, out)), soft_wrap=True)


class LogProgress:
    """Lines for a log: a phase's start, its count every `HEARTBEAT` seconds, and its end"""

    def __init__(
        self,
        console: Console,
        details: dict[Phase, str],
        clock: Callable[[], float],
    ) -> None:
        self._console, self._details, self._clock = console, details, clock
        self._phase: Phase | None = None
        self._ended = True
        self._started = self._last = 0.0

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        pass

    def step(self, step: Step) -> None:
        now = self._clock()
        if step.phase != self._phase or self._ended:
            self._phase, self._ended = step.phase, False
            self._started = self._last = now
            print_plain(self._console, status_line(DOING_VERBS[step.phase], total_text(step)))
        elif now - self._last >= HEARTBEAT and step.done < step.total:
            self._last = now
            print_plain(self._console, status_line(DOING_VERBS[step.phase], count_text(step)))
        if step.done >= step.total:
            self._ended = True
            print_plain(self._console, finished_line(step, self._details, now - self._started))

    def finished(self, built: Built, out: Path) -> None:
        print_plain(self._console, built_line(built, out))
