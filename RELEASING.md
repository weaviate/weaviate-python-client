## How to create releases

### Step 1: Prepare for release
1. Pull latest main
	- Merge any pending PRs
2. Determine what the next version should be, following semantic versioning
3. Create a new branch for the changelog
4. Add a changelog entry to `docs/changelog.rst`
	- `gh pr list --repo weaviate/weaviate-python-client --state merged --search "merged:>=YYYY-MM-DD"` where `YYYY-MM-DD` is the last release date
	- Only add the relevant entries to the changelog
	- Head the entry `Version 4.18.1`. CI rejects a final version whose tagged commit does not have that heading
	- Examples - [minor release](https://github.com/weaviate/weaviate-python-client/releases/tag/v4.18.0), [patch release](https://github.com/weaviate/weaviate-python-client/releases/tag/v4.16.10)
5. Merge back to main
6. Pull main

### Step 2: Create release
Only a tag signed with a YubiKey listed in [`allowed_signers`](allowed_signers) publishes; to get listed, see [Enrolling as a tag signer](#enrolling-as-a-tag-signer). Tags made by `gh release create` or in the GitHub UI are unsigned and publish nothing. Pushing a tag needs the maintain or admin role. Push your own tag: CI rejects one that anyone but its signer pushed.

1. `git release-tag v4.18.1 -m "v4.18.1"`, then enter the YubiKey's PIN and touch it when it blinks. CI rejects a signature made without the PIN. Write a pre-release as `v4.18.1rc0`: the tag must match the version exactly, so CI rejects `v4.18.1-rc0`
2. `git -c gpg.ssh.allowedSignersFile=allowed_signers verify-tag v4.18.1` must print `Good "git" signature for <your email>`. Anything else, including `No principal matched.`, means CI will reject the tag. The tag is still only local, so delete it with `git tag -d v4.18.1`, fix your setup and tag again
3. `git push origin v4.18.1` within an hour. CI rejects a tag signed more than an hour before its run started, and that includes a re-run of the Main workflow. It also rejects a tag signed more than 72 hours ago, so the approval and any re-run of the Release workflow must come before that.

Tags cannot be moved or deleted. If CI rejected a tag you pushed, tag the next version instead.

Never sign a `v*` tag with your enrolled key in a fork or any other copy of this repo. The signature does not say which repo it is for, so CI here would accept that tag if it were pushed to this repo from your GitHub account.

### Step 3: Monitor pipeline
1. Monitor the CICD pipeline
	1. When all tests pass, the Release workflow run `Release <tag> at <commit>` checks the tag signature. It then builds the tagged commit again and checks that its wheels match the ones the Main run built. Only a tag that passes both asks a member of `@weaviate/core` other than you to approve the `pypi` deployment. The run's summary names the signer. Before approving, the approver checks the tag, the commit and the signer. If the summary warns that a pre-release is not on `main`, the approver also reads the changes it links to, because nobody may have reviewed them. If the wheels do not match, a job of the Main run may have replaced its files, so tell `@weaviate/core` before you tag the next version. Re-running the Release run compares the same files and fails again
	2. After approval it checks the signature again and rejects the release if the person who pushed the tag approved it. It then publishes to PyPI and creates a draft GitHub release; publish that draft. The draft has no wheels, because anyone with write access could replace them. PyPI is the only place to get them

### Notes:
- The package version is updated automatically (see setup.cfg)

## Enrolling as a tag signer
Each signer enrols two YubiKeys, a primary and a backup, so losing one does not lock them out. CI accepts a key in `allowed_signers` only together with an attestation file that proves the key was generated on a YubiKey. The attestation must also show that the key was made with `-O verify-required`, so that the YubiKey never signs without its PIN, and that you entered the PIN to make it. Otherwise someone who finds a YubiKey that has no PIN could set their own and sign. All of this is fixed when the key is generated, so a key that fails one of these checks must be made again. This needs OpenSSH 8.7 or later with FIDO support. The OpenSSH that ships with macOS has none, so on a Mac run `brew install openssh`, then `export PATH="$(brew --prefix openssh)/bin:$PATH"` in the shell you enrol from.

Each YubiKey needs firmware 5.7.0 or later, because the attestation of an older one [can be forged](https://www.yubico.com/support/security-advisories/ysa-2024-03/). `ykman info` shows the version. Firmware cannot be upgraded, so replace an older YubiKey. Each YubiKey also needs a FIDO2 PIN; `ykman fido access change-pin` sets one. From the repo root, run `login=octocat` with your own GitHub login. Then plug in your primary YubiKey, run `label=primary` and do steps 1 and 2. Then plug in your backup YubiKey, run `label=backup` and do them again.
1. Generate the key and its attestation, entering the PIN when asked and touching the YubiKey when it blinks:
   ```
   key="$HOME/.ssh/id_ed25519_sk_release_${label}"
   ssh-keygen -t ed25519-sk -f "$key" -C "$(git config user.email) release ${label}" \
     -O resident \
     -O application=ssh:weaviate-release \
     -O verify-required \
     -O challenge=ci/release-signing/attestations/challenge \
     -O write-attestation="${key}.attestation"
   ```
   `-O resident` stores the key on the YubiKey, which makes it ask for the PIN when the key is generated. If it does not ask, the YubiKey has no PIN yet, so set one and generate the key again; CI rejects a key made without the PIN. `-O application=ssh:weaviate-release` keeps the key separate from any other SSH key stored there. CI rejects a key with any other application, because one made for a website's domain could sign a release tag through a passkey prompt on that site.
2. Copy the attestation into the repo, then add a comment line naming you and the YubiKey to `allowed_signers`, followed by the key and your GitHub login. CI accepts your tags only when that account pushes them. It rejects any character in that file that is not printable ASCII, so write your name without accents:
   ```
   cp "${key}.attestation" "ci/release-signing/attestations/$(git config user.email)-${label}.attest"
   echo "# $(git config user.name), YubiKey ${label}" >> allowed_signers
   echo "$(git config user.email) namespaces=\"git\" $(cut -d' ' -f1,2 "${key}.pub") github:${login:?}" >> allowed_signers
   ```
3. Open a PR with `allowed_signers` and your two `.attest` files. CI checks each attestation against Yubico's FIDO CAs in `ci/release-signing/yubico-fido-cas.pem`, and two members of `@weaviate/core` approve it. Approve only if the `Enrolment` run for the PR's last commit is green, and you have confirmed every key it lists as new. Open that run from [this list in the Actions tab](https://github.com/weaviate/weaviate-python-client/actions/workflows/enrolment.yaml?query=event%3Apull_request_target), where each run's name holds its PR number and commit, and not from the checks shown on the PR. Anyone with write access can add a green `Enrolment` check to a PR and link it to fingerprints of their choice. The list shows only `pull_request_target` runs, because those always use `main`'s copy of the workflow. The attestation proves that a key is on a YubiKey, but not whose YubiKey it is. So ask the person named, in person or on a call and not in the PR, for their GitHub login and for the fingerprints that `ssh-keygen -lf ~/.ssh/id_ed25519_sk_release_primary.pub` and the same command for `backup` print. Both must match the workflow run's summary. The workflow uses the checks and CAs from `main`, while the other CI jobs run the PR's own copies. It is red for every PR that changes those checks, and for one that changes signers together with the packages CI installs, so keep such changes out of this PR. If it is red because the PR has more than one merge base with `main`, merge `main` into the PR.

To sign tags, add two git aliases once per laptop. `git release-tag` signs with your primary YubiKey and `git release-tag-backup` with your backup:
```
git config --global alias.release-tag '!PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" git -c gpg.format=ssh -c gpg.ssh.program=ssh-keygen -c user.signingkey=~/.ssh/id_ed25519_sk_release_primary.pub tag -s'
git config --global alias.release-tag-backup '!PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" git -c gpg.format=ssh -c gpg.ssh.program=ssh-keygen -c user.signingkey=~/.ssh/id_ed25519_sk_release_backup.pub tag -s'
```
Do not set an enrolled key as `user.signingkey`. If you sign your commits, git would then use it for each of them, and a PIN prompt for a tag you did not make would be easy to miss. The `PATH` in the aliases makes git sign with Homebrew's `ssh-keygen`, because the one that ships with macOS cannot use a YubiKey.

To remove a signer, delete their lines from `allowed_signers` and their `.attest` files; CI rejects an `.attest` file that proves no listed key.

If a laptop you signed on was compromised, remove both your keys and enrol new ones from a clean laptop, even if you see no bad tag. Malware can use one PIN entry and touch to sign its own release tag, dated months ahead. CI would accept that tag once its date arrives, if it is pushed from your GitHub account while the key is listed. So also revoke your GitHub tokens and SSH keys. You can keep the YubiKeys, because step 1 generates a new key on each.
