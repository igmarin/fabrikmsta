#!/usr/bin/env bash
# Checks for rs-nightshift (runs with job worktree as cwd).
# Mirrors the fast deterministic jobs in .github/workflows/ci.yml. CI-only on purpose:
# coverage (local llvm-cov reads ~43% vs CI's 85% gate), cargo deny/audit (network advisories).
set -euo pipefail

cargo fmt --all -- --check
cargo clippy --all-targets --all-features -- -D warnings
cargo test
cargo test --doc
