"""The lxx command"""

from __future__ import annotations

import cyclopts

from lxx.cli.build import build_command

app = cyclopts.App(name="lxx", help="Build tarot decks and esoterica packs from recipes.")
app.command(build_command, name="build")
