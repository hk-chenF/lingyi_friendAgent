#!/bin/bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_DIR"

echo "Installing frontend dependencies..."
(cd frontend && pnpm install --prefer-frozen-lockfile --prefer-offline --loglevel debug --reporter=append-only)

echo "Building frontend (Next.js static export)..."
(cd frontend && NEXT_PUBLIC_API_BASE="${NEXT_PUBLIC_API_BASE:-}" pnpm run build)

echo "Build completed successfully!"