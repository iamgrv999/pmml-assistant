#!/usr/bin/env bash
# ============================================================
# scripts/test_all.sh
# Run all automated tests (backend + widget).
# Usage: bash scripts/test_all.sh
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$SCRIPT_DIR/.."

BACKEND_FAILURES=0
WIDGET_FAILURES=0

echo "=================================================="
echo " PMML AI Chatbot — Full Test Suite"
echo "=================================================="
echo ""

# ── Backend Tests ───────────────────────────────────────
echo "==> Running Python backend tests..."
cd "$ROOT_DIR/backend"

if [ -f ".venv/bin/python" ]; then
  PYTHON=".venv/bin/python"
elif [ -f ".venv/Scripts/python.exe" ]; then
  PYTHON=".venv/Scripts/python.exe"
else
  PYTHON="python"
  echo "    Warning: no .venv found, using system python"
fi

if $PYTHON -m pytest tests/ -v --tb=short; then
  echo "    ✅ Backend tests passed"
else
  BACKEND_FAILURES=1
  echo "    ❌ Backend tests FAILED"
fi

echo ""

# ── Widget Tests ────────────────────────────────────────
echo "==> Running JavaScript widget tests..."
cd "$ROOT_DIR/widget"

if npm test; then
  echo "    ✅ Widget tests passed"
else
  WIDGET_FAILURES=1
  echo "    ❌ Widget tests FAILED"
fi

echo ""
echo "=================================================="

if [ $BACKEND_FAILURES -eq 0 ] && [ $WIDGET_FAILURES -eq 0 ]; then
  echo " ✅ All tests passed"
  exit 0
else
  echo " ❌ Some tests failed (backend: $BACKEND_FAILURES, widget: $WIDGET_FAILURES)"
  exit 1
fi
