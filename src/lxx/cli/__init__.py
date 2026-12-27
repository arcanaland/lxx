"""The lxx command"""

from __future__ import annotations

import cyclopts

from lxx.cli.build import build_command
from lxx.cli.deck import deck_app
from lxx.cli.recipe import recipe_app

app = cyclopts.App(name="lxx", help="Build tarot decks and esoterica packs from recipes.")
app.command(build_command, name="build")
app.command(recipe_app)
app.command(deck_app)
