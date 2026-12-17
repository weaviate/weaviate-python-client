#!/usr/bin/env bash
# Reject a release that the tag's pusher approved. The pypi environment blocks
# this too, but GitHub does not document whom it blocks after a re-run.
#
# Usage: gh api repos/<repo>/actions/runs/<run-id>/approvals | check-approver.sh <pusher-id>
set -euo pipefail

PUSHER_ID="${1:?usage: check-approver.sh <pusher-id> < approvals.json}"

fail() { echo "REJECTED: $*" >&2; exit 1; }

# Compares user IDs, because a login can change between the push and the approval.
APPROVERS="$(jq -r '.[] | select(.state == "approved" and any(.environments[]; .name == "pypi")) | "\(.user.id) \(.user.login)"')" \
  || fail "could not read this run's approvals"
[[ -n "$APPROVERS" ]] || fail "this run has no approval for the pypi environment"
! grep -q "^$PUSHER_ID " <<<"$APPROVERS" \
  || fail "the tag's pusher approved this release; someone else in @weaviate/core must approve it"
echo "approved by: $(cut -d' ' -f2 <<<"$APPROVERS" | paste -sd' ' -)"
