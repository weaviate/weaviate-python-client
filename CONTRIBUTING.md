### Setup

The commands in this guide assume Bash on macOS or Linux. Use a Python version that satisfies `python_requires` in [setup.cfg](setup.cfg).

From the repository root, create a virtual environment, install the [development](requirements-devel.txt) and [test](requirements-test.txt) dependencies, and install the client in editable mode:

```shell
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-devel.txt -r requirements-test.txt
python -m pip install -e .
```

The newest client versions sometimes require upcoming Weaviate core features. We recommend using Docker (see https://docs.weaviate.io/deploy/installation-guides/docker-installation) to run a local instance of the [latest Weaviate core](https://hub.docker.com/r/semitechnologies/weaviate/tags) for client development.

**Unit and mock tests do not require Docker or a running Weaviate instance.**

Integration tests require Docker. See [Testing](#testing) for the commands.

#### Installation

To install the client in editable mode from outside the repository, specify the path to your checkout:

```shell
python -m pip install -e /PATH/TO/WEAVIATE-PYTHON-CLIENT
```

You can install a particular branch directly from GitHub with:

```shell
pip install git+https://github.com/weaviate/weaviate-python-client.git@BRANCH_NAME
```

If any static analysis tools such as Pylance fail, try installing the package with:
`--config-settings editable_mode=compat` suffix. (e.g. `pip install -e . --config-settings editable_mode=compat`)

### Project structure

The client is organized around the v4 collections API. Commonly changed areas include:

- `weaviate/collections/` for the v4 collection APIs and typed request/response classes.
- `weaviate/connect/` for connection and transport behavior.
- `test/` for unit tests that do not require a running Weaviate instance.
- `mock_tests/` for tests that simulate Weaviate responses.
- `integration/` for tests that require a local Weaviate instance.

### Coordinating changes

Before you start work, check for related issues and open pull requests.

- If an open PR addresses the same problem, discuss any remaining gaps there before opening a competing PR.
- If an issue is labeled `maintainer-owned`, discuss your proposed contribution with the maintainers on the issue before starting work.
- If your change addresses only part of a broader issue, link to it in your PR and explain what remains unresolved.

### Compatibility

Before changing client behavior, check what existing callers observe. For example, when deprecating an argument, compare the request sent to Weaviate for the same input before and after the change. A previously ignored argument can change server state if the client starts honoring it.

- For changes to server interactions, check the [OpenAPI specification](https://github.com/weaviate/weaviate/blob/main/openapi-specs/schema.json) or [gRPC definitions](https://github.com/weaviate/weaviate/tree/main/grpc/proto) for the [server versions the client supports](https://docs.weaviate.io/weaviate/client-libraries/python#releases). Check the server implementation or tests if the expected behavior is unclear.
- For new or changed public APIs, compare the equivalent operation in other Weaviate clients, such as [TypeScript](https://github.com/weaviate/typescript-client), [Go](https://github.com/weaviate/weaviate-go-client), [Java](https://github.com/weaviate/java-client) or [C#](https://github.com/weaviate/csharp-client). Aim for consistent behavior while following Python conventions for names and signatures.
- Treat type annotations, overloads and exports as part of the public API. Keep signatures consistent with runtime behavior. Prefer existing public types to private implementation types.
- Check how the client handles invalid inputs, unsupported server versions and server errors. Reuse the client's existing exception types, warnings and version checks where appropriate.

### Documentation

- Use Google-style docstrings and single backticks for inline code references.
- Describe what callers can rely on. Explain parameters, return values and exceptions when the signature alone doesn't convey their meaning.
- Use implementation comments to explain non-obvious decisions or constraints, not to restate the code.

### Testing

Follow [Setup](#setup) before running tests. Even a single test needs the pytest plugins configured in [pytest.ini](pytest.ini).

- If pytest reports `unrecognized arguments`, check that you installed [requirements-test.txt](requirements-test.txt) in the active environment.
- If mock tests can't import `grpc_health`, check that you installed [requirements-devel.txt](requirements-devel.txt) in the same environment.

#### Choosing what to test

Every test takes time to run, review and maintain. Before adding one, consider what regression it would catch, how likely it is and what the consequences would be. A rare but costly failure can justify a test. A low-impact edge case may not.

Check existing coverage first. Prefer extending an existing test or parameterization when the added case is easy to understand. Exercise the public API where practical and assert observable outcomes rather than implementation details.

- **Strongly prefer integration tests** for behavior that involves Weaviate. They verify that the client and server work together as expected.
- Use unit tests for behavior you can verify entirely within the client.
- **Mock tests should be an exception.** Use them when an integration test is unsuitable for one of these reasons:
  - Neither the server's response nor its resulting state can tell you whether the client behaved correctly. For example, you need to verify outgoing HTTP headers, gRPC metadata or request deadlines that the server accepts without echoing back.
  - The test requires a response that a real Weaviate instance cannot reliably produce, such as a malformed gRPC response.
  - The test requires precise control over network conditions or timing, such as dropping a connection midway through a request.

Don't substitute a mock test for an integration test just because Docker is unavailable or the integration test takes longer to run. If you're blocked from running integration tests locally, report the blocker and what remains unverified in the PR description instead.

If a mock is required, prefer edge-to-edge tests through the public client API. Exercise the real client components together and replace only the external dependency. The mock must enforce the client behavior under test: for example, if the client queried the wrong tenant, would your mock still return the expected objects?

#### Running unit and mock tests

Some mock tests start local HTTP and gRPC servers on the ports defined in [mock_tests/conftest.py](mock_tests/conftest.py).

For most pull requests, run the smallest relevant test target first, for example:

```shell
pytest test/test_server_version.py
pytest mock_tests/test_grpc_config.py
```

To run the full local test groups:

```shell
pytest test
pytest mock_tests
```

#### Integration tests

**Both the start and stop scripts stop existing services in the test Compose project and delete `weaviate-data/` in the repository root.** Check that you can discard that data before starting.

To run the integration tests:

1. Install Docker with a version of Compose that supports [`include`](https://docs.docker.com/reference/compose-file/include/).
2. Start the Weaviate instances. Replace `WEAVIATE_VERSION` with a Weaviate version from the [CI workflow](.github/workflows/main.yaml), without a leading `v`.

```shell
./ci/start_weaviate.sh WEAVIATE_VERSION
```

3. Run the tests.

```shell
pytest integration
```

To clean up, stop the Weaviate instances using the same version, even if the tests failed.

```shell
./ci/stop_weaviate.sh WEAVIATE_VERSION
```

### Linting

#### Set up pre-commit

> **Note**
> We strongly recommend using [pre-commit](https://pre-commit.com/) to automatically run all linters locally on each commit. It is included in `requirements-devel.txt`.

With the virtual environment active, install the Git hook and its dependencies, then run the checks on your feature branch. The branch protection hook fails on `main` even when run manually. Installing the hooks also sets up the Node-based `pyright` hook, which reads `.venv` from [pyrightconfig.json](pyrightconfig.json).

```shell
pre-commit install --install-hooks
pre-commit run --all-files
```

Keep the environment active when committing. The [hooks](.pre-commit-config.yaml) use `python3` and `ruff` from your shell to regenerate type stubs and format code (you can also regenerate stubs directly with [`./tools/stubs_regen.sh`](tools/stubs_regen.sh)). Review `git diff` afterwards because the hooks can modify files you didn't stage.

#### Run linters manually

We use the following tools to ensure a high code quality:
- ruff (formatter), run with `ruff format $FOLDER_WITH_CHANGES`
- flake8 with plugins. Run with `flake8 $FOLDER_WITH_CHANGES`.

Note that all plugins are listed in the `requirements-devel.txt` file and are installed in the first step. CI also runs type checking with `pyright` (included in the pre-commit hooks, not `requirements-devel.txt`).

Before opening a pull request, run the linters on the files you changed:

```shell
ruff format $FOLDER_WITH_CHANGES
ruff check $FOLDER_WITH_CHANGES
flake8 $FOLDER_WITH_CHANGES
```

### Creating a Pull Request

- The main branch is what is released and developed currently.
- Create a focused branch from `main`, for example `feature/YOUR-FEATURE-NAME`, `fix/YOUR-BUG-FIX`, or `docs/YOUR-DOCS-UPDATE`.
- Keep the pull request focused on one change and include tests or documentation updates when relevant.
- Run the relevant tests and linters before requesting review.
- Create the pull request into the main branch.
- The main branch is protected.

### Contributor License Agreement

Contributions to Weaviate python client must be accompanied by a Contributor License Agreement. You (or your employer) retain the copyright to your contribution; this simply gives us permission to use and redistribute your contributions as part of Weaviate Python client. Go to [this page](https://weaviate.io/service/contributor-license-agreement) to read the current agreement.

When [opening a pull request](#creating-a-pull-request), check the box in the [PR template](.github/PULL_REQUEST_TEMPLATE.md) to confirm that you have read and agree to the CLA.

The Weaviate bot may still ask for confirmation. If you've already agreed to the CLA, you don't need to agree again. Otherwise, review the CLA and reply to the bot yourself if you agree.
