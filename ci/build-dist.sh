#!/usr/bin/env bash
# Builds dist/ for main.yaml's build-package job and release.yaml's build job,
# whose wheels release.yaml requires to be byte-identical. --no-isolation builds
# with the pinned packages, and SOURCE_DATE_EPOCH fixes the file times in the wheels.

set -euo pipefail

pip install --require-hashes -r ci/build-requirements.txt
SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
export SOURCE_DATE_EPOCH
python -m build --no-isolation
# weaviate-client-web is wheel-only because its version comes from git tags, which an sdist lacks.
python -m build --wheel --no-isolation --outdir dist packages/web
