#!/usr/bin/env bash
# ============================================================
# scripts/seed_mock_data.py — placeholder launcher
# The actual seed script is Python; this is a shell wrapper.
# Run: python scripts/seed_mock_data.py
# ============================================================
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."
python scripts/seed_mock_data.py "$@"
