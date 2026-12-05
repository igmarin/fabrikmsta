#!/usr/bin/env bash
# Checks for fabrikmsta (runs with the job worktree as cwd). Same as CI: tests, compile, lint.
set -euo pipefail

python3 -m unittest discover -s tests
for f in bin/*; do [ -f "$f" ] && python3 -m py_compile "$f"; done
uvx ruff@0.17.6 check .
uvx ruff@0.17.6 format --check .
