#!/bin/bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_DIR"

PORT="${DEPLOY_RUN_PORT:-5000}"

# 清理 5000 端口残留（绝不碰 9000）
fuser -k "${PORT}/tcp" 2>/dev/null || true
sleep 1

exec npx -y serve frontend/out -l "$PORT"