#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_DIR"

echo "Installing frontend dependencies (preview)..."
(cd frontend && pnpm install --prefer-frozen-lockfile --prefer-offline --loglevel debug --reporter=append-only)