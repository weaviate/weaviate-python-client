# Working on the Weaviate Python client

## Before proposing a change

Before starting work, read [CONTRIBUTING.md](CONTRIBUTING.md) and [check for related issues and open PRs](CONTRIBUTING.md#coordinating-changes).

For a new public API or unclear expected behavior, open an issue for discussion before implementing a change. For bugs, include a minimal reproduction, expected and actual results, and the Python, client and server versions.

## Making changes

- Look for a similar feature or fix in the client. Follow its conventions for naming, validation, error handling, typing and tests where they apply. Avoid introducing abstractions or dependencies the change doesn't need.
- Check whether related operations share the same problem. Change only the paths needed to address the issue consistently.
- Preserve behavior outside the requested change, even if it looks unintentional. Flag unrelated bugs and refactoring opportunities separately.
- For public API or server-facing changes, check [compatibility with Weaviate and other SDKs](CONTRIBUTING.md#compatibility). If you find a discrepancy that affects the change, discuss it with maintainers before deciding which behavior to adopt.
- Follow the [documentation conventions](CONTRIBUTING.md#documentation).

When changing an executor signature, check both the sync and async APIs. Check [tools/stubs.py](tools/stubs.py) to see which stubs it generates. Regenerate those with [`./tools/stubs_regen.sh`](tools/stubs_regen.sh) (with the virtual environment active) or the [pre-commit hooks](CONTRIBUTING.md#set-up-pre-commit) rather than editing them by hand. Review the diff for unrelated changes.

## Verify locally

**You must verify your changes locally before opening a PR.** Do not leave verification to CI or maintainers. The online CI is to be confirmatory.

- For code changes, run the full [unit and mock test suites](CONTRIBUTING.md#testing) and the [linting, formatting and type checks](CONTRIBUTING.md#linting). Unit and mock tests do not require Docker or a running Weaviate instance.
- If dependencies are missing, follow [Setup](CONTRIBUTING.md#setup) to install them rather than skipping checks or overriding the repository's pytest configuration.
- Follow the guide on [choosing what to test](CONTRIBUTING.md#choosing-what-to-test): strongly prefer integration tests, and treat mock tests as an exception. An inability to run integration tests is not a reason to add mock tests. Before adding a test, identify the specific regression it would catch that existing tests would miss.
- Keep exploratory checks and debugging scripts out of the test suite. Remove any temporary files you created before finishing.
- For a bug fix, confirm that the regression test fails for the expected reason before the fix and passes afterwards.
- If an existing test appears to contradict the intended behavior, stop and report the discrepancy rather than deleting, skipping or weakening the test to make the suite pass.
- For changes that depend on server behavior, run the relevant [integration tests](CONTRIBUTING.md#integration-tests). Ask before running scripts that stop existing services or delete data.
- Report the commands you ran and their results in the PR description. If a check is blocked, run the remaining independent checks and report the error and what remains unverified.
- Do not open a PR with known failures introduced by your changes.

## Before opening a pull request

Review the full diff against the target branch. Remove unrelated changes, redundant tests, unnecessary abstractions and comments that restate the code.

Use the [PR template](.github/PULL_REQUEST_TEMPLATE.md), including when submitting through the CLI or API. Ask the contributor to review the linked Contributor License Agreement (CLA) and confirm whether they agree.

Never accept the CLA on the contributor's behalf. Leave the checkbox unchecked unless they explicitly confirm their agreement and authorize you to record it. Approval to open a PR is not CLA acceptance. If a [reply to the bot](CONTRIBUTING.md#contributor-license-agreement) is needed, only the contributor may send it.
