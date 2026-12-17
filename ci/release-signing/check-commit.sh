#!/usr/bin/env bash
# Decide whether a release tag's commit may carry the tag's version. A final
# version must be on main and in the changelog. Any other version passes, with a
# warning for the approver if its commit is not on main.
#
# Usage: check-commit.sh <tag-name> <commit-sha>
# Run from inside a clone that has main as origin/main. Needs GITHUB_REPOSITORY.
set -euo pipefail

TAG="${1:?usage: check-commit.sh <tag-name> <commit-sha>}"
SHA="${2:?usage: check-commit.sh <tag-name> <commit-sha>}"

fail() { echo "REJECTED: $*" >&2; exit 1; }

# Full ref name: git resolves a tag named origin/main before the branch.
# First parent only: a merged PR's own commits are on main too, but review
# covered only the merge.
ON_MAIN=""
grep -qxF -- "$SHA" <(git rev-list --first-parent refs/remotes/origin/main) && ON_MAIN=1

if [[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  [[ -n "$ON_MAIN" ]] \
    || fail "$TAG is a final release, but $SHA is not on main's first-parent line; tag the merge commit on main"
  # Without this, a signed v9.9.9 on any commit of main would pass every check.
  CHANGELOG="$(git show "$SHA:docs/changelog.rst")" || fail "$SHA has no docs/changelog.rst"
  grep -qxF -- "Version ${TAG#v}" <<<"$CHANGELOG" \
    || fail "docs/changelog.rst at $SHA has no 'Version ${TAG#v}' heading; add a heading for the next version and tag that"
  echo "$TAG is on main and in the changelog"
elif [[ -n "$ON_MAIN" ]]; then
  echo "$TAG is on main"
else
  echo "WARNING: $TAG is NOT on main, so nobody may have reviewed its code. Before you approve, read https://github.com/${GITHUB_REPOSITORY:?}/compare/main...$SHA"
fi
