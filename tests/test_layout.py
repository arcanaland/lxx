"""Which parts of lxx may import which, read from the source"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "src" / "lxx"

# Imports point one way, so each part tests without the ones above it
ALLOWED: dict[str, set[str]] = {
    "images": {"images"},
    "arcana": set(),
    "archive": set(),
    "recipes": {"recipes", "arcana", "archive", "images.geometry", "images.hashes"},
    "inputs": {"inputs", "images"},
    "esoterica": {"esoterica", "recipes"},
    "decks": {"decks", "recipes", "images", "inputs", "arcana", "archive"},
    "cli": {"images", "arcana", "archive", "recipes", "inputs", "esoterica", "decks"},
}


def _part(path: Path) -> str:
    return path.relative_to(SRC).with_suffix("").parts[0]


def _imports(path: Path) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            out.add(node.module)
            if node.module == "lxx":
                out |= {f"lxx.{alias.name}" for alias in node.names}
    return out


def _allowed(module: str, allowed: set[str]) -> bool:
    name = module.removeprefix("lxx.")
    return any(name == a or name.startswith(f"{a}.") for a in allowed)


MODULES = sorted(p for p in SRC.rglob("*.py") if p.parent != SRC or p.stem != "__init__")


@pytest.mark.parametrize("path", MODULES, ids=lambda p: str(p.relative_to(SRC)))
def test_imports_point_one_way(path: Path) -> None:
    part = _part(path)
    assert part in ALLOWED, f"{part} isn't in the layout"
    ours = {m for m in _imports(path) if m == "lxx" or m.startswith("lxx.")} - {"lxx"}
    assert {m for m in ours if not _allowed(m, ALLOWED[part])} == set()


@pytest.mark.parametrize("path", sorted((SRC / "images").rglob("*.py")), ids=lambda p: p.name)
def test_images_know_nothing_about_file_models(path: Path) -> None:
    assert not any(m.split(".")[0] == "pydantic" for m in _imports(path))


def test_only_one_module_imports_libarcana() -> None:
    importers = {p.relative_to(SRC) for p in MODULES if "arcana_tarot" in _imports(p)}
    assert importers == {Path("arcana.py")}


def test_only_the_store_imports_sqlite() -> None:
    importers = {p.relative_to(SRC) for p in MODULES if "sqlite3" in _imports(p)}
    assert importers == {Path("inputs/store.py")}


def test_only_the_cli_knows_the_terminal() -> None:
    terminal = {"cyclopts", "rich"}
    importers = {
        p.relative_to(SRC) for p in MODULES if {m.split(".")[0] for m in _imports(p)} & terminal
    }
    assert importers == {Path("cli.py")}
