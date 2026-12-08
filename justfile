default: check

# Every gate: lint, then tests
check: lint test

test:
    uv run --frozen pytest -q

lint:
    uv run --frozen ruff check
    uv run --frozen ruff format --check
    uv run --frozen ty check
    uv run --frozen rumdl check .
    ./scripts/slop-guard.sh
