default: check

# Every gate: lint, then tests
check: lint test

test:
    uv run --frozen pytest -q

run *ARGS:
  uv run lxx {{ARGS}}

# Rewrite Python and Markdown in place
fmt:
    uv run --frozen ruff format
    uv run --frozen rumdl fmt .

lint:
    uv run --frozen ruff check
    uv run --frozen ruff format --check
    uv run --frozen tombi format --check
    uv run --frozen tombi lint --error-on-warnings
    uv run --frozen ty check
    uv run --frozen lint-imports --no-cache
    uv run --frozen rumdl check .
    ./scripts/slop-guard.sh

# Build REV from a clean worktree and check it is ready to tag
release-check rev="origin/main":
    ./scripts/release.sh check {{rev}}

# Check REV, then tag it v<version> and push the tag, which publishes the release
[confirm("Tag and push? CI publishes a GitHub Release from the tag. [y/N]")]
release rev="origin/main":
    ./scripts/release.sh tag {{rev}}

# Check a published release against a local build of its tag, and install it three ways
release-verify version:
    ./scripts/release.sh verify {{version}}
