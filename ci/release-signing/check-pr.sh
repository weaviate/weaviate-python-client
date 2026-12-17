#!/usr/bin/env bash
# Check the release signers a PR would put on main, with main's own checks and
# CAs. enrolment.yaml runs this from main, so a PR cannot change what it does.
#
# Usage: check-pr.sh <pr-commit>
# Run from the root of a checkout of main that has fetched the commit. The PR's
# files are only read out of git as data, never checked out or run.
set -euo pipefail

PR="${1:?usage: check-pr.sh <pr-commit>}"
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR=ci/release-signing

fail() { echo "REJECTED: $*" >&2; exit 1; }

# With several merge bases, git and GitHub can each compare with a different one,
# and neither may show that the PR restores a removed signer.
BASE="$(git merge-base --all HEAD "$PR")" || fail "the PR shares no commit with main"
[[ "$BASE" != *$'\n'* ]] || fail "the PR has more than one merge base with main; merge main into the PR"

# The three dots leave out what main changed after the PR branched off.
changed() { git diff --no-renames --name-only "HEAD...$PR" -- "$@"; }

ALL="$(changed allowed_signers "$DIR")"
[[ -n "$ALL" ]] || { echo "OK: the PR changes no release signer and no check"; exit 0; }

# Neither the tests nor the pinned packages decide here which keys are accepted.
CHECKS="$(changed "$DIR" ":(exclude,glob)$DIR/attestations/*.attest" ":(exclude)$DIR/test" ":(exclude)$DIR/requirements.txt")"
[[ -z "$CHECKS" ]] || fail "the PR changes the checks themselves, so main's copy cannot vouch for it. Review these by hand, and enrol signers in a separate PR:
$CHECKS"

# release.yaml runs these packages where it checks a tag, builds and publishes.
# Approvers who look for new keys could miss a change to them.
SIGNERS="$(changed allowed_signers "$DIR/attestations")"
PACKAGES="$(changed "$DIR/requirements.txt" ci/build-requirements.txt)"
[[ -z "$SIGNERS" || -z "$PACKAGES" ]] || fail "the PR changes both release signers and packages that CI installs. Move these to a separate PR:
$PACKAGES"

ODD="$(git ls-tree -r "$PR" -- allowed_signers "$DIR" | awk '$1 != "100644" && $1 != "100755"')"
[[ -z "$ODD" ]] || fail "the PR adds something other than a regular file: $ODD"

T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
mkdir "$T/attestations"
# cat-file gives the raw bytes. A checkout would apply the PR's .gitattributes.
git cat-file blob "$PR:allowed_signers" > "$T/allowed_signers" || fail "the PR has no allowed_signers"
# A crafted name such as ../../x does not get here, because CHECKS holds every
# changed path that is not directly in attestations/.
while IFS= read -r -d '' name; do
  git cat-file blob "$PR:$DIR/attestations/$name" > "$T/attestations/$name" || fail "could not read $name"
done < <(git ls-tree -z --name-only "$PR:$DIR/attestations")

"$HERE/check-allowlist.sh" "$T/allowed_signers"
python3 -P "$HERE/check-attestations.py" "$T/allowed_signers" "$T/attestations"

# An attestation proves that a key is on a YubiKey, but not whose YubiKey it is.
OLD="$(git cat-file blob "$BASE:allowed_signers" 2>/dev/null)" || OLD=""
NEW=""
: > "$T/new_keys"
while IFS= read -r line || [[ -n "$line" ]]; do
  [[ -z "${line// }" || "$line" == \#* ]] && continue
  read -r name _ type key github <<<"$line"
  grep -qxF -- "$key" <(cut -d' ' -f4 <<<"$OLD") || printf '%s\n' "$line" >> "$T/new_keys"
  grep -qxF -- "$line" <<<"$OLD" && continue
  NEW+="  $name $github $(ssh-keygen -l -f - <<<"$type $key" | cut -d' ' -f2)"$'\n'
done < "$T/allowed_signers"

# A PR that copies a listed key's attestation still merges cleanly after main
# removes that key, and brings it back. Comparing with the merge base, not with
# main, also rejects the copy when main removes the key after this check ran.
for f in "$T"/attestations/*.attest; do
  if git cat-file blob "$BASE:$DIR/attestations/${f##*/}" 2>/dev/null | cmp -s - "$f"; then rm "$f"; fi
done
python3 -P "$HERE/check-attestations.py" "$T/new_keys" "$T/attestations" >/dev/null \
  || fail "each .attest file the PR adds, changes or renames must prove a key that allowed_signers did not list where the PR branched off"

if [[ -n "$NEW" ]]; then
  echo "NEW KEYS. Before you approve, confirm each fingerprint and GitHub login with that person directly, not in the PR:"
  printf '%s' "$NEW"
else
  echo "The PR adds no key"
fi
