<#
.SYNOPSIS
    FxGuard 1-Command Reproducible Local Environment Bootstrap (Windows PowerShell)
.DESCRIPTION
    Starts the containerized stack (FastAPI, Worker, PostgreSQL, Redis, Prometheus, Grafana),
    waits for readiness probes, and seeds initial multi-currency FX and budget data.
#>
$ErrorActionPreference = "Stop"

Write-Host "=== [1/4] Validating Docker Compose configuration ===" -ForegroundColor Cyan
docker compose config -q

Write-Host "=== [2/4] Building and starting FxGuard stack (API, Worker, Postgres, Redis, Prometheus, Grafana) ===" -ForegroundColor Cyan
docker compose up -d --build

Write-Host "=== [3/4] Waiting for FxGuard API Readiness Probe (/health/ready) ===" -ForegroundColor Cyan
$maxRetries = 30
$ready = $false
for ($i = 1; $i -le $maxRetries; $i++) {
    try {
        $resp = Invoke-RestMethod -Uri "http://localhost:8000/health/ready" -Method Get -TimeoutSec 2
        if ($resp.status -eq "ready") {
            $ready = $true
            Write-Host "FxGuard API is READY (DB: $($resp.database), Redis: $($resp.redis), Breaker: $($resp.circuit_breaker))" -ForegroundColor Green
            break
        }
    } catch {
        Write-Host "Waiting for API container ($i/$maxRetries)..."
        Start-Sleep -Seconds 2
    }
}

if (-not $ready) {
    Write-Error "FxGuard API did not become ready in time. Check 'docker compose logs fx-api'."
}

Write-Host "=== [4/4] Seeding initial multi-currency FX rates, budgets, expenses, and alert rules ===" -ForegroundColor Cyan
$seedResult = Invoke-RestMethod -Uri "http://localhost:8000/api/v1/admin/seed" -Method Post
$seedResult | ConvertTo-Json -Depth 4 | Write-Host

Write-Host "`nFxGuard is up and running!" -ForegroundColor Green
Write-Host "  - FinOps & Chaos Dashboard UI : http://localhost:8000"
Write-Host "  - OpenAPI / Swagger Docs      : http://localhost:8000/docs"
Write-Host "  - Prometheus Metrics          : http://localhost:8000/metrics"
Write-Host "  - Prometheus Web UI           : http://localhost:9090"
Write-Host "  - Grafana Dashboards          : http://localhost:3000 (admin / fxguard_admin)"
