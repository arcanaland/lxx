#!/bin/bash
# Release steps that run on a maintainer's machine. CI builds and publishes;
# these check what it will publish, tag it, and check what it published.
#
#   release.sh check [REV]    build REV from a clean worktree and check it
#   release.sh tag [REV]      check, then tag v<version> and push the tag
#   release.sh verify VERSION check a published release against a local build
set -euo pipefail

repo=arcanaland/lxx

die() {
  echo "release: $*" >&2
  exit 1
}

work=$(mktemp -d -t lxx-release.XXXXXX)
cleanup() {
  rm -rf "$work"
  git worktree prune
}
trap cleanup EXIT

# Run a command in a fresh worktree of $1, so nothing untracked in this checkout can reach it.
in_clean_worktree() {
  local commit=$1 tree
  shift
  tree=$(mktemp -d -p "$work" tree.XXXXXX)
  git worktree add --quiet --detach "$tree" "$commit"
  (cd "$tree" && "$@")
  git worktree remove --force "$tree"
}

build_clean() {
  in_clean_worktree "$1" uv build --quiet --sdist --wheel -o "$2" .
}

wheel_version() {
  unzip -p "$1"/*.whl '*.dist-info/METADATA' | sed -n 's/^Version: //p'
}

changelog_section() {
  awk -v head="## [$2]" '
    index($0, "## [") == 1 { on = (index($0, head) == 1); next }
    on
  ' <(git show "$1:CHANGELOG.md")
}

# Prints the version on stdout, after building and checking $1. Everything else goes to stderr.
check() {
  local rev=${1:-origin/main} commit version

  git fetch --quiet --tags origin
  commit=$(git rev-parse --verify "$rev^{commit}") || die "no commit $rev"
  git merge-base --is-ancestor "$commit" origin/main || die "$rev isn't on origin/main"
  echo "commit: $commit" >&2

  build_clean "$commit" "$work/dist"
  version=$(wheel_version "$work/dist")
  echo "version: $version" >&2

  if git rev-parse --quiet --verify "refs/tags/v$version" >/dev/null; then
    die "v$version is already tagged"
  fi
  git show "$commit:CHANGELOG.md" | grep -qE "^## \[${version//./\\.}\] - [0-9]{4}-[0-9]{2}-[0-9]{2}\$" ||
    die "CHANGELOG.md's heading for $version has no date"
  changelog_section "$commit" "$version" | grep -q '[^[:space:]]' ||
    die "CHANGELOG.md has no section for $version"
  if changelog_section "$commit" "$version" | grep -q 'TODO(adam)'; then
    die "CHANGELOG.md's section for $version still has a TODO"
  fi

  echo "running just check in a clean worktree" >&2
  in_clean_worktree "$commit" just check >&2

  (cd "$work/dist" && sha256sum -- *) >&2
  echo "$version"
}

tag() {
  local rev=${1:-origin/main} commit version
  version=$(check "$rev")
  commit=$(git rev-parse --verify "$rev^{commit}")
  git tag -a "v$version" -m "lxx $version" "$commit"
  git push origin "v$version"
  echo "pushed v$version; when the release workflow finishes: just release-verify $version"
}

verify() {
  local version=${1:?usage: release.sh verify VERSION} name local_sum published_sum
  local assets=$work/release

  gh release download "v$version" --repo "$repo" --dir "$assets"
  (cd "$assets" && sha256sum --check --strict SHA256SUMS)

  git fetch --quiet --tags origin
  build_clean "v$version" "$work/dist"
  for name in "lxx-$version-py3-none-any.whl" "lxx-$version.tar.gz"; do
    [ -f "$assets/$name" ] || die "the release has no $name"
    local_sum=$(sha256sum "$work/dist/$name" | cut -d' ' -f1)
    published_sum=$(sha256sum "$assets/$name" | cut -d' ' -f1)
    if [ "$local_sum" != "$published_sum" ]; then
      die "$name differs from a local build ($published_sum published, $local_sum local)"
    fi
    gh attestation verify "$assets/$name" --repo "$repo" >/dev/null
    echo "$name: matches a local build, attestation verified"
  done

  local wheel=$assets/lxx-$version-py3-none-any.whl
  UV_TOOL_DIR=$work/tools UV_TOOL_BIN_DIR=$work/bin \
    uv tool install --quiet "git+https://github.com/$repo@v$version"
  "$work/bin/lxx" --help >/dev/null
  echo "uv tool install from git: ok"

  uv venv --quiet -p 3.14 "$work/uv-venv"
  VIRTUAL_ENV=$work/uv-venv uv pip install --quiet "$wheel"
  "$work/uv-venv/bin/lxx" --help >/dev/null
  echo "uv pip install of the wheel: ok"

  uv venv --quiet --seed -p 3.14 "$work/pip-venv"
  "$work/pip-venv/bin/pip" install --quiet "$wheel"
  "$work/pip-venv/bin/lxx" --help >/dev/null
  echo "pip install of the wheel: ok"
}

case ${1:-} in
check) check "${2:-}" >/dev/null ;;
tag) tag "${2:-}" ;;
verify) verify "${2:-}" ;;
*) die "usage: release.sh check [REV] | tag [REV] | verify VERSION" ;;
esac
