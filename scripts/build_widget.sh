#!/usr/bin/env bash
# ============================================================
# scripts/build_widget.sh
# Build the widget for production distribution.
# Usage: bash scripts/build_widget.sh [--outdir <path>]
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$SCRIPT_DIR/.."
WIDGET_DIR="$ROOT_DIR/widget"

echo "==> Building PMML Chatbot Widget..."
cd "$WIDGET_DIR"

# Install deps if node_modules missing
if [ ! -d "node_modules" ]; then
  echo "==> Installing widget dependencies..."
  npm ci
fi

# Run build
npm run build

echo ""
echo "==> Build complete. Output files:"
ls -lh dist/
echo ""
echo "Distributable assets:"
echo "  widget/dist/pmml-chatbot.js"
echo "  widget/dist/pmml-chatbot.css"
echo ""
echo "To embed on a website, add to your page layout:"
echo '  <link rel="stylesheet" href="https://your-cdn/pmml-chatbot.css">'
echo '  <script src="https://your-cdn/pmml-chatbot.js" data-pmml-chatbot data-api-base-url="https://your-api" defer></script>'
