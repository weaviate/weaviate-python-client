#!/usr/bin/env bash
# Decide whether a pushed release tag was signed, with a YubiKey's PIN and touch,
# by a key in allowed_signers whose owner also pushed it. release.yaml runs this
# from main before it publishes.
#
# Usage: verify-tag.sh <tag-name> [expected-commit-sha]
# Run from inside the repo that holds the tag.
#
# Environment:
#   PUSHER            GitHub login that pushed the tag (required)
#   ALLOWED_SIGNERS   allowlist file (default: allowed_signers at the repo root)
#   ATTESTATIONS      attestation dir (default: attestations next to this script)
#   FIDO_CAS          CAs an attestation must chain to (default: yubico-fido-cas.pem)
#   REQUIRE_UV        0 or 1; 0 accepts a touch without the PIN (default 1)
#   STARTED_AT        Unix time the tag's CI run started (default: now)
#
# Needs python3 3.11 or later with the `cryptography` package. -P keeps a file
# in this directory, such as base64.py, from replacing a module the checks import.
set -euo pipefail

# set -e, a usage error or a crashed check exits without calling fail. The trap
# exits 1 itself, because bash 3.2 (macOS) would exit 0 after a usage error.
DECIDED=""
trap '[[ -n "$DECIDED" ]] || { echo "REJECTED: verify-tag.sh stopped before it accepted the tag; the reason is above" >&2; exit 1; }' EXIT
fail() { DECIDED=1; echo "REJECTED: $*" >&2; exit 1; }

TAG="${1:?usage: verify-tag.sh <tag-name> [expected-commit-sha]}"
EXPECT_SHA="${2:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ALLOWED="${ALLOWED_SIGNERS:-$HERE/../../allowed_signers}"
ATTEST_DIR="${ATTESTATIONS:-$HERE/attestations}"
CAS="${FIDO_CAS:-$HERE/yubico-fido-cas.pem}"
REQUIRE_UV="${REQUIRE_UV:-1}"
STARTED_AT="${STARTED_AT:-$(date +%s)}"
REF="refs/tags/$TAG"
MAX_AGE=3600   # the signer guide tells signers to push within an hour
MAX_DRIFT=300  # a signer's clock may run this far ahead of GitHub's
MAX_WAIT=$((72 * 3600))  # leaves time for the approval and for re-runs

[[ "$STARTED_AT" =~ ^[0-9]+$ ]] || fail "STARTED_AT '$STARTED_AT' is not a Unix time"
# Any other value, such as "true", would silently skip the PIN check.
[[ "$REQUIRE_UV" =~ ^[01]$ ]] || fail "REQUIRE_UV '$REQUIRE_UV' is not 0 or 1"

# 1. The allowlist holds only FIDO keys, each proven by an attestation to come
#    from a YubiKey, else refuse to run at all. A software key can take the
#    sk- text shape and set the touch flag itself.
"$HERE/check-allowlist.sh" "$ALLOWED" >/dev/null
python3 -P "$HERE/check-attestations.py" "$ALLOWED" "$ATTEST_DIR" --cas "$CAS" >/dev/null

# 2. It must be an annotated tag object (lightweight tags cannot be signed),
#    named what the ref says, pointing at the commit we were told about.
[[ "$(git cat-file -t "$REF" 2>/dev/null)" == "tag" ]] \
  || fail "$TAG is not an annotated tag"
TAG_BODY="$(git cat-file tag "$REF")"
[[ "$(sed -n 's/^type //p' <<<"$TAG_BODY" | head -1)" == "commit" ]] \
  || fail "$TAG does not point at a commit"
[[ "$(sed -n 's/^tag //p' <<<"$TAG_BODY" | head -1)" == "$TAG" ]] \
  || fail "tag object was signed under a different name than $TAG"
# git drops gpgsig lines before it checks the signature, so nobody signed them.
[[ "$(sed -e '/^$/q' -e 's/ .*/:/' <<<"$TAG_BODY")" == $'object:\ntype:\ntag:\ntagger:' ]] \
  || fail "$TAG has header lines other than one each of object, type, tag and tagger"
# A forged object can say "type commit" and point at a tree.
SHA="$(git rev-parse -q --verify "$REF^{commit}" 2>/dev/null)" \
  || fail "$TAG does not point at a commit"
[[ -z "$EXPECT_SHA" || "$SHA" == "$EXPECT_SHA" ]] \
  || fail "tag points at $SHA, expected $EXPECT_SHA"

# 3. Cryptographic check against the allowlist.
VERIFY_OUT="$(git -c gpg.ssh.allowedSignersFile="$ALLOWED" verify-tag "$REF" 2>&1)" \
  || fail "signature not accepted: $VERIFY_OUT"
SIGNER="$(sed -n 's/^Good "git" signature for \(.*\) with .*/\1/p' <<<"$VERIFY_OUT" | head -1)"
[[ -n "$SIGNER" ]] || fail "could not identify signer: $VERIFY_OUT"

# 4. The signature must carry the touch flag, and the PIN flag unless
#    REQUIRE_UV=0. ssh-keygen -Y verify does not check either.
UV_ARG=()
[[ "$REQUIRE_UV" == "1" ]] && UV_ARG=(--require-uv)
FLAGS_OUT="$(python3 -P "$HERE/sk_flags.py" ${UV_ARG[@]+"${UV_ARG[@]}"} <<<"$TAG_BODY" 2>&1)" \
  || fail "$FLAGS_OUT"
# Nothing may follow the signature: git accepts such bytes, but nobody signed
# them. Read the object itself, since $(...) drops trailing newlines and NULs.
{ git cat-file tag "$REF" | tail -c 29 | cmp -s - <(printf '\n-----END SSH SIGNATURE-----\n') \
  && [[ "$(git cat-file tag "$REF" | grep -ac '^-----END SSH SIGNATURE-----')" == 1 ]]; } \
  || fail "$TAG does not end with its signature"

# 5. CI started within an hour of signing, so a signed tag abandoned on a
#    laptop or an old tag's re-run publishes nothing. The tagger date is part
#    of what the signer signed. Only the header counts, not the message.
TAGGED_AT="$(sed -n -e '/^$/q' -e 's/^tagger .*> \([0-9][0-9]*\) [-+][0-9][0-9][0-9][0-9]$/\1/p' <<<"$TAG_BODY")"
# Bash carries on after an arithmetic error, which a missing date would cause.
[[ "$TAGGED_AT" =~ ^[0-9]{1,11}$ ]] || fail "$TAG does not have a valid tagger date"
AGE=$((10#$STARTED_AT - 10#$TAGGED_AT))
(( AGE <= MAX_AGE )) \
  || fail "$TAG was signed $((AGE / 60)) minutes before its CI run started, over the limit of $((MAX_AGE / 60)); tag the next version"
(( AGE >= -MAX_DRIFT )) \
  || fail "$TAG is dated $((-AGE / 60)) minutes after its CI run started; check your clock and tag the next version"
# A re-run of the Release workflow keeps STARTED_AT, so check the clock too.
NOW="$(date +%s)"
(( NOW - 10#$TAGGED_AT <= MAX_WAIT )) \
  || fail "$TAG was signed more than $((MAX_WAIT / 3600)) hours ago; tag the next version"

# 6. The signer pushed the tag. A signature does not say which repo it is for, so
#    anyone else could push a tag that the signer made in a fork. Go by the key,
#    because other lines can repeat the signer's name: every line that holds the
#    key must name the pusher.
FP="$(sed -n 's/^Good "git" signature for .* key \(SHA256:[A-Za-z0-9+/]*\)$/\1/p' <<<"$VERIFY_OUT" | head -1)"
[[ -n "$FP" ]] || fail "could not read the signing key's fingerprint: $VERIFY_OUT"
LOGINS=""
while read -r _ _ type key login; do
  if [[ "$(ssh-keygen -l -f - <<<"$type $key" | cut -d' ' -f2)" == "$FP" ]]; then
    LOGINS+="${login#github:}"$'\n'
  fi
done < <(grep -v -e '^#' -e '^ *$' "$ALLOWED")
[[ -n "$LOGINS" && -n "${PUSHER:-}" ]] && ! grep -qvixF -- "$PUSHER" <<<"${LOGINS%$'\n'}" \
  || fail "$TAG was signed by $SIGNER but pushed by GitHub user '${PUSHER:-}', and allowed_signers does not list the key $FP for that user alone; the signer must tag the next version and push it"

echo "ACCEPTED: $TAG -> $SHA"
echo "  signer: $SIGNER, who pushed it as GitHub user $PUSHER"
echo "  $FLAGS_OUT"
echo "  signed $((AGE / 60)) minutes before its CI run started"
DECIDED=1
