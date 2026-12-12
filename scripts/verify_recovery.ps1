<#
.SYNOPSIS
    Automated Reliability, Chaos Engineering, DLQ Self-Healing & PostgreSQL Backup/Restore Drill
.DESCRIPTION
    Executes all 3 user flows including the failure & recovery runbook against the running stack
    and saves verifiable evidence artifacts into `docs/evidence/`.
#>
$ErrorActionPreference = "Stop"
$EvidenceDir = Join-Path $PSScriptRoot "..\docs\evidence"
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null

$ReportLog = Join-Path $EvidenceDir "recovery_drill_evidence.txt"
"================================================================================" | Out-File $ReportLog -Encoding utf8
"FxGuard Automated Reliability & Disaster Recovery Drill Evidence" | Add-Content $ReportLog
"Executed At: $(Get-Date -Format o)" | Add-Content $ReportLog
"================================================================================" | Add-Content $ReportLog

Write-Host "1. Seeding baseline data..." -ForegroundColor Cyan
$seed = Invoke-RestMethod -Uri "http://localhost:8000/api/v1/admin/seed" -Method Post
"`n[STEP 1] Baseline Seed State:`n$($seed | ConvertTo-Json -Depth 4)" | Add-Content $ReportLog

Write-Host "2. Injecting Chaos Fault (External FX API Outage + Downstream Webhook Outage)..." -ForegroundColor Yellow
$chaosOn = Invoke-RestMethod -Uri "http://localhost:8000/api/v1/admin/chaos" -Method Post -ContentType "application/json" -Body '{"simulate_fx_outage": true, "simulate_webhook_outage": true}'
"`n[STEP 2] Chaos Mode Activated:`n$($chaosOn | ConvertTo-Json -Depth 4)" | Add-Content $ReportLog

Write-Host "3. Triggering 3 FX synchronization cycles to trip Circuit Breaker and populate Redis DLQ..." -ForegroundColor Yellow
for ($i = 1; $i -le 3; $i++) {
    $sync = Invoke-RestMethod -Uri "http://localhost:8000/api/v1/rates/sync" -Method Post
}
$degradedHealth = Invoke-RestMethod -Uri "http://localhost:8000/health/ready" -Method Get
$dlqStatus = Invoke-RestMethod -Uri "http://localhost:8000/api/v1/admin/dlq" -Method Get
"`n[STEP 3] Degraded Readiness & Circuit Breaker State (Expected: OPEN, DLQ > 0):`n$($degradedHealth | ConvertTo-Json -Depth 4)" | Add-Content $ReportLog
"`n[STEP 3b] Redis Dead-Letter Queue (DLQ) Backlog Snapshot:`n$($dlqStatus | ConvertTo-Json -Depth 5)" | Add-Content $ReportLog

Write-Host "4. Verifying business continuity during outage (Recording EUR expense using LKG Fallback rate)..." -ForegroundColor Cyan
$expenseDuringOutage = Invoke-RestMethod -Uri "http://localhost:8000/api/v1/expenses" -Method Post -ContentType "application/json" -Body '{"budget_id": 1, "description": "DR Drill Cloud Failover Capacity", "category": "disaster-recovery", "original_amount": 180.0, "original_currency": "EUR"}'
"`n[STEP 4] Expense Recorded During Upstream FX Outage (rate_was_stale=True):`n$($expenseDuringOutage | ConvertTo-Json -Depth 4)" | Add-Content $ReportLog

Write-Host "5. Restoring upstream health and executing Redis DLQ Replay self-healing procedure..." -ForegroundColor Green
$chaosOff = Invoke-RestMethod -Uri "http://localhost:8000/api/v1/admin/chaos" -Method Post -ContentType "application/json" -Body '{"simulate_fx_outage": false, "simulate_webhook_outage": false}'
$replayResult = Invoke-RestMethod -Uri "http://localhost:8000/api/v1/admin/dlq/replay" -Method Post
$recoveredHealth = Invoke-RestMethod -Uri "http://localhost:8000/health/ready" -Method Get
"`n[STEP 5] DLQ Replay Result:`n$($replayResult | ConvertTo-Json -Depth 4)" | Add-Content $ReportLog
"`n[STEP 5b] Post-Recovery Readiness State (Expected: CLOSED, DLQ = 0):`n$($recoveredHealth | ConvertTo-Json -Depth 4)" | Add-Content $ReportLog

Write-Host "6. Executing PostgreSQL Database Backup & Point-in-Time Restore Drill..." -ForegroundColor Cyan
$backupFile = Join-Path $EvidenceDir "pg_backup_snapshot.sql"
docker exec fxguard-postgres pg_dump -U fxguard -d fxguard --clean --if-exists > $backupFile
$beforeCount = (Invoke-RestMethod -Uri "http://localhost:8000/api/v1/expenses" -Method Get).Count

# Simulate accidental table deletion of expenses and restore from pg_dump
docker exec fxguard-postgres psql -U fxguard -d fxguard -c "DELETE FROM expenses;" | Out-Null
$afterWipeCount = (Invoke-RestMethod -Uri "http://localhost:8000/api/v1/expenses" -Method Get).Count

Get-Content $backupFile | docker exec -i fxguard-postgres psql -U fxguard -d fxguard | Out-Null
$afterRestoreCount = (Invoke-RestMethod -Uri "http://localhost:8000/api/v1/expenses" -Method Get).Count

"`n[STEP 6] PostgreSQL Backup & Restore Verification:" | Add-Content $ReportLog
"  - Expenses count before simulated data loss : $beforeCount" | Add-Content $ReportLog
"  - Expenses count after accidental DELETE    : $afterWipeCount" | Add-Content $ReportLog
"  - Expenses count after pg_dump RESTORE      : $afterRestoreCount" | Add-Content $ReportLog

Write-Host "7. Capturing Prometheus SLI/SLO metrics snapshot..." -ForegroundColor Cyan
$metricsSnapshot = Join-Path $EvidenceDir "prometheus_metrics_snapshot.txt"
(Invoke-WebRequest -Uri "http://localhost:8000/metrics" -UseBasicParsing).Content | Out-File $metricsSnapshot -Encoding utf8

Write-Host "Recovery drill completed successfully! Evidence written to $ReportLog" -ForegroundColor Green
