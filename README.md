# Septuagint

> Almost as good as 72 dudes producing byte-identical holy texts

`lxx` is a packaging tool to create Tarot decks and esoterica packs compatible with [Tarot Canvas](https://github.com/arcanaland/tarot-canvas).

## Install

```bash
uv tool install git+https://github.com/arcanaland/lxx@v0.2.0
```

## Usage

```bash
lxx build --out dist/ recipe
```

<!-- TODO: Adam to describe `lxx deck fit-corners CARDS` -->

## Development

```bash
uv sync
uv run lefthook install   # format and lint on every commit
just check                # lint and test
```
