#!/usr/bin/env bash
# Exit non-zero unless every entry in an allowed_signers file is a FIDO key in
# exactly the shape below. A software key would drop the touch requirement, and
# an option such as cert-authority would trust keys that are not listed.
#
# Usage: check-allowlist.sh <allowed_signers-file>
set -euo pipefail

ALLOWED="${1:?usage: check-allowlist.sh <allowed_signers-file>}"
# OpenSSH reads a " in the name as a quote and drops the whole entry.
ENTRY='^[^[:space:]#"]+ namespaces="git" sk-(ssh-ed25519|ecdsa-sha2-nistp256)@openssh\.com [A-Za-z0-9+/]+=*$'

fail() { echo "REJECTED: $*" >&2; exit 1; }

[[ -f "$ALLOWED" ]] || fail "allowlist $ALLOWED not found"
n=0
while IFS= read -r line || [[ -n "$line" ]]; do
  n=$((n + 1))
  [[ -z "${line// }" || "$line" == \#* ]] && continue
  [[ "$line" =~ $ENTRY ]] \
    || fail "allowlist line $n is not '<email> namespaces=\"git\" sk-ssh-ed25519@openssh.com <key>': ${line%% *}"
  # ssh-keygen refuses a key whose encoded type differs from the label.
  ssh-keygen -l -f - <<<"${line#* namespaces=\"git\" }" >/dev/null 2>&1 \
    || fail "allowlist line $n holds a key that does not match its sk- type: ${line%% *}"
done < "$ALLOWED"
echo "allowlist OK: $ALLOWED"
