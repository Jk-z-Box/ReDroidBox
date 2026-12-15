#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
for f in install.sh rbox ci/check.sh media-index/compile.sh; do bash -n "$f"; done
for f in android/*.sh; do sh -n "$f"; done
python3 -m py_compile lib/*.py android/*.py media-index/redroid-shared-index
python3 -m unittest discover -s tests -v
sha256sum -c --quiet SHA256SUMS
