#!/usr/bin/env bash
# FxGuard 1-Command Reproducible Local Environment Bootstrap (Linux / macOS / WSL)
set -euo pipefail

echo "=== [1/4] Validating Docker Compose configuration ==="
docker compose config -q

echo "=== [2/4] Building and starting FxGuard stack ==="
docker compose up -d --build

echo "=== [3/4] Waiting for FxGuard API Readiness Probe (/health/ready) ==="
for i in {1..30}; do
  if curl -fsS http://localhost:8000/health/ready >/dev/null 2>&1; then
    echo "FxGuard API is READY!"
    break
  fi
  echo "Waiting for API container ($i/30)..."
  sleep 2
done

echo "=== [4/4] Seeding initial multi-currency FX rates, budgets, expenses, and alert rules ==="
curl -fsS -X POST http://localhost:8000/api/v1/admin/seed
echo ""
echo "FxGuard is ready at http://localhost:8000 (Grafana: http://localhost:3000)"
