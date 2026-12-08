default: check

# Every gate: lint, then tests
check: lint test

test:
    uv run --frozen pytest -q

lint:
    uv run --frozen ruff check
    uv run --frozen ruff format --check
    uv run --frozen tombi format --check
    uv run --frozen tombi lint --error-on-warnings
    uv run --frozen ty check
    ./scripts/slop-guard.sh
