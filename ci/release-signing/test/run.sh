#!/usr/bin/env bash
# Exercises the release-signing scripts without hardware, using software-emulated FIDO keys.
# Needs: git, jq, ssh-keygen, python3 3.11 or later with the `cryptography` package.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
VERIFY="$HERE/../verify-tag.sh"
CHECK_ALLOWLIST="$HERE/../check-allowlist.sh"
CHECK_ATTEST="$HERE/../check-attestations.py"
REPO_ALLOWLIST="$HERE/../../../allowed_signers"
FAKE="$HERE/fake_sk.py"
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
PASS=0; FAILED=0

export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
export PUSHER=signer  # the GitHub login that entry() gives every key

git init -q -b main "$W/repo"
cd "$W/repo" || exit 1
git config user.name test; git config user.email test@example.com
git config maintenance.auto false  # it trips over the forged v-tree tag
git commit -q --allow-empty -m "initial"

# Keys: touch only, PIN only, touch+PIN, an outsider (touch+PIN), and a plain
# software SSH key.
PUB_TOUCH="$(python3 "$FAKE" keygen "$W/touch.key" 01)"
PUB_NOTOUCH="$(python3 "$FAKE" keygen "$W/notouch.key" 04)"
PUB_PIN="$(python3 "$FAKE" keygen "$W/pin.key" 05)"
PUB_OUTSIDER="$(python3 "$FAKE" keygen "$W/outsider.key" 05)"
ssh-keygen -q -t ed25519 -N "" -f "$W/plain" -C plain
PUB_PLAIN="$(cut -d' ' -f1,2 "$W/plain.pub")"

entry() { echo "$1@example.com namespaces=\"git\" $2 github:signer"; } # <name> <public key>
{ echo "# test allowlist"; entry alice "$PUB_TOUCH"; entry bob "$PUB_NOTOUCH"; entry carol "$PUB_PIN"; } > "$W/allowed"
{ cat "$W/allowed"; entry mallory "$PUB_PLAIN"; } > "$W/allowed_with_plain"
# A software key whose trailing comment names an sk- key type.
{ cat "$W/allowed"; entry mallory "$PUB_PLAIN sk-ssh-ed25519@openssh.com x"; } > "$W/allowed_disguised"
{ cat "$W/allowed"; entry mallory "$PUB_TOUCH" | sed 's/ /&cert-authority,/'; } > "$W/allowed_ca"
# A valid-looking entry after a cert-authority prefix; only the ^ anchor stops it.
{ cat "$W/allowed"; echo "p cert-authority $PUB_TOUCH $(entry x "$PUB_TOUCH")"; } > "$W/allowed_prefixed"
# A plain key labelled as a FIDO key.
{ cat "$W/allowed"; entry mallory "sk-ssh-ed25519@openssh.com ${PUB_PLAIN#* }"; } > "$W/allowed_mislabelled"
# OpenSSH would drop this entry, so its signer could not sign.
{ cat "$W/allowed"; entry 'dave"' "$PUB_OUTSIDER"; } > "$W/allowed_quote"
sed 's/ github:signer$//' "$W/allowed" > "$W/allowed_no_login"

fake_tag() { # <tag> <keyfile> [git tag args...]
  local tag="$1" key="$2"; shift 2
  [[ $# -gt 0 ]] || set -- -m "release $tag"
  git -c gpg.format=ssh -c gpg.ssh.program="$FAKE" -c user.signingkey="$key" tag -s "$tag" "$@"
}

report() { # <want> <description> <rc> <output>
  if { [[ "$1" == accept && $3 -eq 0 ]] || [[ "$1" == reject && $3 -ne 0 ]]; }; then
    PASS=$((PASS+1)); printf 'ok    %-52s %s\n' "$2" "$({ grep -m1 '^REJECTED: ' || tail -1; } <<<"$4" | cut -c1-90)"
  else
    FAILED=$((FAILED+1)); printf 'FAIL  %s (wanted %s)\n%s\n' "$2" "$1" "$4"
  fi
}

expect() { # <accept|reject> <description> [VAR=value ...] <verify-tag.sh args...>
  local want="$1" desc="$2" out rc; shift 2
  local envs=()
  while [[ $# -gt 0 && "$1" == *=* ]]; do envs+=("$1"); shift; done
  out="$(env ALLOWED_SIGNERS="$W/allowed" ATTESTATIONS="$W/att" FIDO_CAS="$W/ca.pem" \
    ${envs[@]+"${envs[@]}"} "$VERIFY" "$@" 2>&1)"; rc=$?
  if [[ "$want" == reject && $rc -ne 0 ]] && ! grep -q '^REJECTED: ' <<<"$out"; then
    FAILED=$((FAILED+1)); printf 'FAIL  %s (rejected without a REJECTED: line)\n%s\n' "$desc" "$out"
    return
  fi
  report "$want" "$desc" "$rc" "$out"
}

expect_out() { # <accept|reject> <description> <text the output must hold> <command...>
  local want="$1" desc="$2" text="$3" out rc; shift 3
  out="$("$@" 2>&1)"; rc=$?
  [[ "$out" == *"$text"* ]] \
    || { FAILED=$((FAILED+1)); printf 'FAIL  %s (rc=%s, without: %s)\n%s\n' "$desc" "$rc" "$text" "$out"; return; }
  report "$want" "$desc" "$rc" "$out"
}

expect_allowlist() { # <accept|reject> <description> <allowed_signers file>
  local out rc
  out="$("$CHECK_ALLOWLIST" "$3" 2>&1)"; rc=$?
  report "$1" "$2" "$rc" "$out"
}

expect_attest() { # <accept|reject> <description> <allowed_signers file> <attestations dir>
  local out rc
  out="$(python3 "$CHECK_ATTEST" "$3" "$4" --cas "$W/ca.pem" 2>&1)"; rc=$?
  report "$1" "$2" "$rc" "$out"
}

expect_allowlist accept "the repo's allowed_signers holds only FIDO keys" "$REPO_ALLOWLIST"
expect_allowlist reject "allowlist with a plain software key" "$W/allowed_with_plain"
expect_allowlist reject "allowlist with a software key, sk- type in comment" "$W/allowed_disguised"
expect_allowlist reject "allowlist with a cert-authority entry" "$W/allowed_ca"
expect_allowlist reject "allowlist entry behind a cert-authority prefix" "$W/allowed_prefixed"
expect_allowlist reject "allowlist with a plain key labelled sk-" "$W/allowed_mislabelled"
expect_allowlist reject "allowlist name with a double quote" "$W/allowed_quote"
expect_allowlist reject "allowlist entries without a GitHub login" "$W/allowed_no_login"

# Attestations from a test CA, standing in for Yubico's. The rogue CA has the
# same name, so only its signature tells them apart.
python3 "$FAKE" ca "$W/ca"; python3 "$FAKE" ca "$W/rogue"
mkdir "$W/att"; printf 'test challenge' > "$W/att/challenge"
for k in touch notouch pin; do
  python3 "$FAKE" attest "$W/$k.key" "$W/ca" "$W/att/challenge" "$W/att/$k.attest"
done
variant() { cp -R "$W/att" "$W/att-$1"; echo "$W/att-$1"; }

expect_attest accept "every allowlisted key has an attestation" "$W/allowed" "$W/att"
d="$(variant missing)"; rm "$d/pin.attest"
expect_attest reject "a key without an attestation" "$W/allowed" "$d"
d="$(variant rogue)"
python3 "$FAKE" attest "$W/pin.key" "$W/rogue" "$d/challenge" "$d/pin.attest"
expect_attest reject "attestation from another CA of the same name" "$W/allowed" "$d"
d="$(variant challenge)"; printf 'other challenge' > "$d/challenge"
expect_attest reject "attestations over a different challenge" "$W/allowed" "$d"
# A genuine attestation with the attested key swapped for a software key.
d="$(variant swapped)"
python3 "$FAKE" attest "$W/touch.key" "$W/ca" "$d/challenge" "$d/outsider.attest" "$W/outsider.key"
{ cat "$W/allowed"; entry mallory "$PUB_OUTSIDER"; } > "$W/allowed_outsider"
expect_attest reject "attestation with its key swapped for another" "$W/allowed_outsider" "$d"
d="$(variant junk)"; printf 'junk' > "$d/junk.attest"
expect_attest reject "a broken attestation no key needs" "$W/allowed" "$d"
# Left behind when its key was removed, it would let the key return unnoticed.
d="$(variant orphan)"
python3 "$FAKE" attest "$W/outsider.key" "$W/ca" "$d/challenge" "$d/outsider.attest"
expect_attest reject "a valid attestation no key needs" "$W/allowed" "$d"
expect_attest accept "the same attestation once its key is listed" "$W/allowed_outsider" "$d"
# Files that a search for *.attest would miss, and a link to a good one.
for stray in .hidden.attest upper.ATTEST sub/nested.attest link.attest; do
  d="$(variant "stray-${stray//\//-}")"; mkdir -p "$(dirname "$d/$stray")"
  if [[ $stray == link.attest ]]; then ln -s pin.attest "$d/$stray"; else printf 'junk' > "$d/$stray"; fi
  expect_attest reject "attestations dir also holds $stray" "$W/allowed" "$d"
done
# Keys made without -O verify-required: no credProtect at all, and level 2,
# which lets the YubiKey sign without the PIN when given the key handle.
for level in 0 2; do
  pub="$(python3 "$FAKE" keygen "$W/cp$level.key" 05 "$level")"
  d="$(variant "cp$level")"
  python3 "$FAKE" attest "$W/cp$level.key" "$W/ca" "$d/challenge" "$d/cp$level.attest"
  { cat "$W/allowed"; entry mallory "$pub"; } > "$W/allowed_cp$level"
  expect_attest reject "a key with credProtect $level instead of 3" "$W/allowed_cp$level" "$d"
done
pub="$(python3 "$FAKE" keygen "$W/nopin.key" 05 3 050700 0)"
d="$(variant nopin)"
python3 "$FAKE" attest "$W/nopin.key" "$W/ca" "$d/challenge" "$d/nopin.attest"
{ cat "$W/allowed"; entry mallory "$pub"; } > "$W/allowed_nopin"
expect_attest reject "a key made without the PIN" "$W/allowed_nopin" "$d"
# OpenSSH's default application, a website's domain, and a longer name.
for app in ssh: example.com ssh:weaviate-release2; do
  pub="$(python3 "$FAKE" keygen "$W/app.key" 05 3 050700 1 "$app")"
  d="$(variant "app-$app")"
  python3 "$FAKE" attest "$W/app.key" "$W/ca" "$d/challenge" "$d/app.attest"
  { cat "$W/allowed"; entry mallory "$pub"; } > "$W/allowed_app"
  expect_out reject "a key with application $app" "the key's application is '$app'" \
    python3 "$CHECK_ATTEST" "$W/allowed_app" "$d" --cas "$W/ca.pem"
done
# Firmware 5.6.9, 5.10.0, a version of two bytes, and none. All other keys have 5.7.0.
for fw in 050609 050a00 0508 ''; do
  want=reject; [[ $fw != 050a00 ]] || want=accept
  pub="$(python3 "$FAKE" keygen "$W/fw$fw.key" 05 3 "$fw")"
  d="$(variant "fw$fw")"
  python3 "$FAKE" attest "$W/fw$fw.key" "$W/ca" "$d/challenge" "$d/fw.attest"
  { cat "$W/allowed"; entry mallory "$pub"; } > "$W/allowed_fw"
  expect_attest "$want" "a key with firmware bytes '$fw'" "$W/allowed_fw" "$d"
done

# Put in a comment, where no other check looks at them.
for byte in '\0' '\r' '\t' '\0177' '\0303\0251'; do
  { cat "$W/allowed"; printf '# a%bb\n' "$byte"; } > "$W/allowed_byte"
  expect_allowlist reject "allowlist with byte $byte" "$W/allowed_byte"
  expect_attest reject "attestation check, allowlist with byte $byte" "$W/allowed_byte" "$W/att"
done

fake_tag v-pin "$W/pin.key"
expect accept "allowlisted FIDO key, PIN and touch" v-pin
expect accept "tag points at the expected commit" v-pin "$(git rev-parse HEAD)"
expect accept "pusher's login in another case" PUSHER=SIGNER v-pin
expect reject "pusher unknown" PUSHER= v-pin
# alice may push her own tags, but not carol's.
sed '/^alice/s/github:signer/github:alice/' "$W/allowed" > "$W/allowed_alice"
expect reject "tag pushed by another listed signer" ALLOWED_SIGNERS="$W/allowed_alice" PUSHER=alice v-pin
# git names the first line that holds the signing key, and a name can repeat,
# change case or be a pattern. Only the key decides who may push.
as() { sed "s/github:signer\$/github:$1/"; } # <login>
{ cat "$W/allowed"; entry carol "$PUB_PIN" | as mallory; } > "$W/allowed_twice"
expect reject "signer's key listed again for another login" ALLOWED_SIGNERS="$W/allowed_twice" PUSHER=mallory v-pin
expect reject "signer's key listed again, signer pushes" ALLOWED_SIGNERS="$W/allowed_twice" v-pin
{ entry mallory "$PUB_PIN" | as mallory; cat "$W/allowed"; } > "$W/allowed_renamed"
expect reject "signer's key first listed under another name" ALLOWED_SIGNERS="$W/allowed_renamed" PUSHER=mallory v-pin
{ entry '*' "$PUB_PIN" | as mallory; cat "$W/allowed"; } > "$W/allowed_pattern"
expect reject "signer's key first listed under a pattern" ALLOWED_SIGNERS="$W/allowed_pattern" PUSHER=mallory v-pin
for name in carol CAROL; do
  { cat "$W/allowed"; entry "$name" "$PUB_OUTSIDER" | as mallory; } > "$W/allowed_name"
  expect reject "signer's name as $name on another key and login" ALLOWED_SIGNERS="$W/allowed_name" ATTESTATIONS="$W/att-orphan" PUSHER=mallory v-pin
done
{ cat "$W/allowed"; entry carol "$PUB_OUTSIDER"; } > "$W/allowed_second"
fake_tag v-second "$W/outsider.key"
expect accept "signer's second key" ALLOWED_SIGNERS="$W/allowed_second" ATTESTATIONS="$W/att-orphan" v-second
expect reject "signer's second key, pushed by another" ALLOWED_SIGNERS="$W/allowed_second" ATTESTATIONS="$W/att-orphan" PUSHER=alice v-second

# Without overrides, as in CI, the allowlist is allowed_signers at the repo root
# and the attestations and CAs sit next to the script.
TREE="$W/tree/ci/release-signing"
mkdir -p "$TREE"
cp "$HERE"/../*.sh "$HERE/../sk_flags.py" "$CHECK_ATTEST" "$TREE/"
cp "$W/allowed" "$W/tree/allowed_signers"
cp -R "$W/att" "$TREE/attestations"
cp "$W/ca.pem" "$TREE/yubico-fido-cas.pem"
cp -R "$W/tree" "$W/pr"  # for the check-pr.sh tests below
out="$(env -u ALLOWED_SIGNERS -u ATTESTATIONS -u FIDO_CAS "$TREE/verify-tag.sh" v-pin 2>&1)"; rc=$?
report accept "default allowlist, attestations and CAs" "$rc" "$out"
echo 'raise SystemExit("REJECTED: planted base64.py ran")' > "$TREE/base64.py"
out="$(env -u ALLOWED_SIGNERS -u ATTESTATIONS -u FIDO_CAS "$TREE/verify-tag.sh" v-pin 2>&1)"; rc=$?
report accept "a base64.py next to the scripts is not imported" "$rc" "$out"
rm "$TREE/attestations/pin.attest"
out="$(env -u ALLOWED_SIGNERS -u ATTESTATIONS -u FIDO_CAS "$TREE/verify-tag.sh" v-pin 2>&1)"; rc=$?
report reject "default attestations dir lacks the signer's key" "$rc" "$out"

# These stop the script outside its own checks.
expect reject "no tag name given"
expect reject "attestation check crashes on a broken CA file" FIDO_CAS="$W/plain.pub" v-pin

fake_tag v-nested "$W/pin.key" -m "nested" v-pin 2>/dev/null
expect reject "signed tag pointing at another tag" v-nested

# git tag refuses this object; only a hand-written one gets here.
printf 'object %s\ntype commit\ntag v-tree\ntagger test <test@example.com> %s +0000\n\nforged\n' \
  "$(git rev-parse 'HEAD^{tree}')" "$(date +%s)" > "$W/tree-tag"
git update-ref refs/tags/v-tree "$(git hash-object -t tag -w --literally "$W/tree-tag")" 2>/dev/null
expect reject "tag object says commit but points at a tree" v-tree

fake_tag v-notouch "$W/notouch.key"
expect reject "allowlisted FIDO key, no touch flag" v-notouch

fake_tag v-outsider "$W/outsider.key"
expect reject "FIDO key not on the allowlist" v-outsider
expect reject "allowlisted fake FIDO key without attestation" ALLOWED_SIGNERS="$W/allowed_outsider" v-outsider

git -c gpg.format=ssh -c user.signingkey="$W/plain" tag -s v-plain -m "release"
expect reject "plain software SSH key" v-plain
out="$(git cat-file tag v-plain | python3 "$HERE/../sk_flags.py" 2>&1)"; rc=$?
report reject "sk_flags.py: plain (non-FIDO) signature type" "$rc" "$out"
expect reject "plain software key added to allowlist" ALLOWED_SIGNERS="$W/allowed_with_plain" v-plain
expect reject "good tag, but allowlist has a software key" ALLOWED_SIGNERS="$W/allowed_with_plain" v-pin

git tag v-lightweight
expect reject "lightweight (unsigned) tag" v-lightweight

git tag -a v-unsigned -m "annotated, unsigned"
expect reject "annotated but unsigned tag" v-unsigned

git update-ref refs/tags/v-renamed "$(git rev-parse refs/tags/v-pin)"
expect reject "signed tag object pushed under another name" v-renamed

# git verifies the last signature block; a touched one pasted into the message
# must not stand in for the untouched signature git checked.
{ echo "release"; echo; git cat-file tag v-pin | sed -n '/^-----BEGIN SSH SIGNATURE-----/,/^-----END SSH SIGNATURE-----/p'; } > "$W/msg"
fake_tag v-embedded "$W/notouch.key" --cleanup=verbatim -F "$W/msg"
expect reject "no-touch signature, touched one pasted in message" v-embedded

fake_tag v-touch "$W/touch.key"
expect reject "touch-only signature, PIN required by default" v-touch
expect accept "touch-only signature with REQUIRE_UV=0" REQUIRE_UV=0 v-touch
expect reject "REQUIRE_UV set to something other than 0 or 1" REQUIRE_UV=true v-pin

# Unsigned bytes after the signature. The last one ends in an END line too.
n=0
for extra in '\n' '\0' 'x\n' 'x\n-----END SSH SIGNATURE-----\n'; do
  n=$((n+1)); fake_tag "v-extra$n" "$W/pin.key"
  { git cat-file tag "v-extra$n"; printf %b "$extra"; } > "$W/extra-tag"
  git update-ref "refs/tags/v-extra$n" "$(git hash-object -t tag -w --literally "$W/extra-tag")"
  expect reject "bytes after the signature: $extra" "v-extra$n"
done

# git skips gpgsig lines when it checks a signature, so this one still verifies.
fake_tag v-gpgsig "$W/pin.key"
git cat-file tag v-gpgsig | awk '{ print } $0 == "tag v-gpgsig" { print "gpgsig unsigned text" }' > "$W/gpgsig-tag"
git update-ref refs/tags/v-gpgsig "$(git hash-object -t tag -w --literally "$W/gpgsig-tag")"
expect reject "unsigned gpgsig line in the header" v-gpgsig

# git tag always writes a date; sign an object without one.
printf 'object %s\ntype commit\ntag v-undated\ntagger a <a@example.com>\n\nundated\n' "$(git rev-parse HEAD)" > "$W/undated"
python3 "$FAKE" -Y sign -n git -f "$W/pin.key" "$W/undated"
git update-ref refs/tags/v-undated "$(cat "$W/undated" "$W/undated.sig" | git hash-object -t tag -w --literally --stdin)"
expect_out reject "signed tag without a tagger date" "does not have a valid tagger date" \
  env ALLOWED_SIGNERS="$W/allowed" ATTESTATIONS="$W/att" FIDO_CAS="$W/ca.pem" "$VERIFY" v-undated

# git takes the tagger date from GIT_COMMITTER_DATE.
GIT_COMMITTER_DATE="1136073600 +0000" fake_tag v-2006 "$W/pin.key"
expect reject "tag signed in 2006" v-2006
GIT_COMMITTER_DATE="1924992000 +0000" fake_tag v-2031 "$W/pin.key"
expect reject "tag dated 2031" v-2031
T=$(date +%s)
GIT_COMMITTER_DATE="$T +0100" fake_tag v-dated "$W/pin.key"
expect accept "CI started 59 minutes after signing" STARTED_AT=$((T + 3540)) v-dated
expect reject "CI (re-)started 61 minutes after signing" STARTED_AT=$((T + 3660)) v-dated
# The Release run is re-run later, with the start time of its first attempt.
for hours in 71 73; do
  S=$((T - hours * 3600)); want=accept; [[ $hours -le 72 ]] || want=reject
  GIT_COMMITTER_DATE="$S +0000" fake_tag "v-${hours}h" "$W/pin.key"
  expect "$want" "re-run $hours hours after signing" STARTED_AT=$((S + 600)) "v-${hours}h"
done

git commit -q --allow-empty -m "second"
expect reject "tag points at a different commit than expected" v-pin "$(git rev-parse HEAD)"

# check-commit.sh. main merges a PR whose own commit already lists 1.1.0.
export GITHUB_REPOSITORY=weaviate/test
git checkout -q -b feature; mkdir docs; printf 'Version 1.1.0\n-------------\n' > docs/changelog.rst
git add docs; git commit -q -m "feature"
git checkout -q main; git merge -q --no-ff -m "merge feature" feature
git update-ref refs/remotes/origin/main main
git tag origin/main feature  # git resolves a short origin/main to this tag
commit_is() { # <accept|reject> <description> <text the output must hold> <tag> <commit>
  expect_out "$1" "$2" "$3" "$HERE/../check-commit.sh" "$4" "$(git rev-parse "refs/heads/$5")"
}
commit_is accept "final version on main and in the changelog" "in the changelog" v1.1.0 main
commit_is reject "final version that the changelog lacks" "no 'Version 1.1.1' heading" v1.1.1 main
commit_is reject "final version on a merged PR's own commit" "not on main's first-parent line" v1.1.0 feature
commit_is accept "pre-release on main" "v1.2.0rc0 is on main" v1.2.0rc0 main
commit_is accept "pre-release not on main" "WARNING: v1.2.0rc0 is NOT on main" v1.2.0rc0 feature

# check-approver.sh, with the fields it reads from GitHub's answer. The tag's pusher is user 1.
approval() { printf '{"state":"%s","environments":[{"name":"%s"}],"user":{"id":%s,"login":"user%s"}}' "$1" "$2" "$3" "$3"; }
approved_by() { # <accept|reject> <description> <text the output must hold> <approvals JSON>
  expect_out "$1" "$2" "$3" "$HERE/../check-approver.sh" 1 <<<"$4"
}
approved_by accept "approved by someone else" "approved by: user12" "[$(approval approved pypi 12)]"
approved_by reject "approved by the pusher" "pusher approved" "[$(approval approved pypi 1)]"
approved_by reject "approved by someone else, then by the pusher" "pusher approved" "[$(approval approved pypi 12),$(approval approved pypi 1)]"
approved_by reject "only a rejection" "no approval" "[$(approval rejected pypi 12)]"
approved_by reject "only an approval for another environment" "no approval" "[$(approval approved docs 12)]"
approved_by reject "GitHub returned an error" "could not read" '{"message":"Not Found"}'
approved_by reject "GitHub returned nothing" "no approval" ""

# check-pr.sh in a checkout of main. Every PR starts one commit behind main, whose
# last commit changed a check, so that change must not count as the PR's.
cd "$W/pr" || exit 1
git init -q -b main; git config user.name test; git config user.email test@example.com
S=ci/release-signing
git add -A; git commit -q -m "old main"
echo "# newer" >> $S/verify-tag.sh; git commit -q -am "main"

expect_pr() { # <accept|reject> <description> <text the output must hold> <function that edits the PR>
  git checkout -q -B pr main~1; "$4"; git add -A; git commit -q --allow-empty -m "$2"; git checkout -q main
  expect_out "$1" "$2" "$3" $S/check-pr.sh pr
}
enrol() { cp "$W/allowed_outsider" allowed_signers; cp "$W/att-orphan/outsider.attest" $S/attestations/; }
pr_other() { echo hi > README.md; }
pr_packages() { echo "# bump" > $S/requirements.txt; }
pr_relogin() { sed '/^carol/s/github:signer/github:mallory/' "$W/allowed" > allowed_signers; }
pr_remove() { sed '/^carol/d' "$W/allowed" > allowed_signers; git rm -q $S/attestations/pin.attest; }
pr_no_proof() { cp "$W/allowed_outsider" allowed_signers; }
pr_own_ca() {
  enrol; python3 "$FAKE" attest "$W/outsider.key" "$W/rogue" $S/attestations/challenge $S/attestations/outsider.attest
  cat "$W/rogue.pem" >> $S/yubico-fido-cas.pem
}
pr_own_script() { pr_no_proof; echo 'print("attestations OK")' > $S/check-attestations.py; }
pr_challenge() { echo other > $S/attestations/challenge; }
pr_moved() { git mv ci tools; }
pr_link() { enrol; ln -sf pin.attest $S/attestations/link.attest; }
pr_authority() { cp "$W/allowed_ca" allowed_signers; }
pr_replace() { pr_remove; entry carol "$PUB_OUTSIDER" >> allowed_signers; cp "$W/att-orphan/outsider.attest" $S/attestations/; }
# After main removes carol, either of these still merges cleanly and lists that key again.
pr_copy() { grep '^carol' "$W/allowed" >> allowed_signers; cp $S/attestations/pin.attest $S/attestations/copy.attest; }
pr_copy_relogin() { pr_relogin; cp $S/attestations/pin.attest $S/attestations/copy.attest; }
pr_enrol_packages() { enrol; pr_packages; }
pr_remove_build() { pr_remove; echo "# bump" > ci/build-requirements.txt; }
expect_pr accept "PR that touches nothing here" "changes no release signer" pr_other
expect_pr accept "PR that bumps the pinned packages" "The PR adds no key" pr_packages
fingerprint() { ssh-keygen -l -f - <<<"$1" | cut -d' ' -f2; }
NEW="not in the PR:"$'\n'"  " # only the key that follows is listed as new
expect_pr accept "PR that enrols an attested key" "${NEW}mallory@example.com github:signer $(fingerprint "$PUB_OUTSIDER")" enrol
expect_pr accept "PR that changes a signer's GitHub login" "${NEW}carol@example.com github:mallory $(fingerprint "$PUB_PIN")" pr_relogin
expect_pr accept "PR that removes a signer" "The PR adds no key" pr_remove
expect_pr accept "PR that replaces a signer's key" "${NEW}carol@example.com github:signer $(fingerprint "$PUB_OUTSIDER")" pr_replace
expect_pr reject "PR that copies a listed key's attestation" "copy.attest: proves no key" pr_copy
expect_pr reject "PR that does so under another GitHub login" "copy.attest: proves no key" pr_copy_relogin
expect_pr reject "PR that enrols a key and bumps the packages" "separate PR:"$'\n'"$S/requirements.txt" pr_enrol_packages
expect_pr reject "PR that removes a signer and bumps build packages" "separate PR:"$'\n'"ci/build-requirements.txt" pr_remove_build
expect_pr reject "PR that enrols a key without attestation" "proves this key was generated on a YubiKey" pr_no_proof
expect_pr reject "PR that brings its own CA" "$S/yubico-fido-cas.pem" pr_own_ca
expect_pr reject "PR that replaces a check script" "$S/check-attestations.py" pr_own_script
expect_pr reject "PR that changes the challenge" "$S/attestations/challenge" pr_challenge
expect_pr reject "PR that moves the checks away" "$S/verify-tag.sh" pr_moved
expect_pr reject "PR with a symlinked attestation" "other than a regular file" pr_link
expect_pr reject "PR that adds a cert-authority entry" "allowlist line 5 is not" pr_authority
# main merged an older branch, and the PR merged main from before that.
git checkout -q -b older main~1; git commit -q --allow-empty -m "older"
git checkout -q -B pr older; git merge -q -m "merge main" main
git checkout -q main; git merge -q -m "merge older" older
expect_out reject "PR with two merge bases" "more than one merge base" $S/check-pr.sh pr

echo
echo "$PASS passed, $FAILED failed"
[[ $FAILED -eq 0 ]]
