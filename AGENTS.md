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
- Check existing coverage first. Each new test should protect a distinct behavior or catch a specific regression.
- Prefer extending existing tests, parameterizations and fixtures when they fit the scenario.
- Prefer edge-to-edge tests that exercise behavior through the public interface. Assert observable outcomes rather than implementation details, so tests remain valid if the implementation changes.
- For a bug fix, confirm that the regression test fails for the expected reason before the fix and passes afterwards.
- For changes that depend on server behavior, run the relevant [integration tests](CONTRIBUTING.md#integration-tests). Ask before running scripts that stop existing services or delete data.
- Report the commands you ran and their results in the PR description. If a check is blocked, run the remaining independent checks and report the error and what remains unverified.
- Do not open a PR with known failures introduced by your changes.

## Before opening a pull request

Review the full diff against the target branch. Remove unrelated changes, redundant tests, unnecessary abstractions and comments that restate the code.

Use the [PR template](.github/PULL_REQUEST_TEMPLATE.md), including when submitting through the CLI or API. Ask the contributor to review the linked Contributor License Agreement (CLA) and confirm whether they agree.

Never accept the CLA on the contributor's behalf. Leave the checkbox unchecked unless they explicitly confirm their agreement and authorize you to record it. Approval to open a PR is not CLA acceptance. If a [reply to the bot](CONTRIBUTING.md#contributor-license-agreement) is needed, only the contributor may send it.
