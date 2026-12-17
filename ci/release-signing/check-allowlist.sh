#!/usr/bin/env bash
# Exit non-zero unless every entry in an allowed_signers file is a FIDO key in
# exactly the shape below. A software key would drop the touch requirement, and
# an option such as cert-authority would trust keys that are not listed.
#
# Usage: check-allowlist.sh <allowed_signers-file>
set -euo pipefail

ALLOWED="${1:?usage: check-allowlist.sh <allowed_signers-file>}"
# OpenSSH reads a " in the name as a quote and drops the whole entry. It ignores
# the github: field, which verify-tag.sh compares with the tag's pusher.
ENTRY='^[^[:space:]#"]+ namespaces="git" sk-(ssh-ed25519|ecdsa-sha2-nistp256)@openssh\.com [A-Za-z0-9+/]+=* github:[A-Za-z0-9_-]+$'

fail() { echo "REJECTED: $*" >&2; exit 1; }

[[ -f "$ALLOWED" ]] || fail "allowlist $ALLOWED not found"
# On a NUL, a CR or a non-ASCII byte, bash, Python and OpenSSH can each read
# different entries. `read` below drops NULs, so look at the raw bytes first.
BAD="$(LC_ALL=C tr -c '\n -~' '\001' < "$ALLOWED" | LC_ALL=C awk '/\001/ { print NR }')" \
  || fail "could not read allowlist $ALLOWED"
[[ -z "$BAD" ]] || fail "allowlist holds bytes other than printable ASCII on line ${BAD//$'\n'/, }"
n=0
while IFS= read -r line || [[ -n "$line" ]]; do
  n=$((n + 1))
  [[ -z "${line// }" || "$line" == \#* ]] && continue
  [[ "$line" =~ $ENTRY ]] \
    || fail "allowlist line $n is not '<email> namespaces=\"git\" sk-ssh-ed25519@openssh.com <key> github:<login>': ${line%% *}"
  # ssh-keygen refuses a key whose encoded type differs from the label.
  ssh-keygen -l -f - <<<"${line#* namespaces=\"git\" }" >/dev/null 2>&1 \
    || fail "allowlist line $n holds a key that does not match its sk- type: ${line%% *}"
done < "$ALLOWED"
echo "allowlist OK: $ALLOWED"
