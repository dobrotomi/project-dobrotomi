#!/usr/bin/env bash
# Automated Reliability, Chaos Engineering, DLQ Self-Healing & PostgreSQL Backup/Restore Drill (Linux/macOS)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EVIDENCE_DIR="${SCRIPT_DIR}/../docs/evidence"
mkdir -p "${EVIDENCE_DIR}"

REPORT_LOG="${EVIDENCE_DIR}/recovery_drill_evidence.txt"
{
  echo "================================================================================"
  echo "FxGuard Automated Reliability & Disaster Recovery Drill Evidence"
  echo "Executed At: $(date -Iseconds)"
  echo "================================================================================"
} > "${REPORT_LOG}"

echo "1. Seeding baseline data..."
SEED=$(curl -fsS -X POST http://localhost:8000/api/v1/admin/seed)
printf "\n[STEP 1] Baseline Seed State:\n%s\n" "${SEED}" >> "${REPORT_LOG}"

echo "2. Injecting Chaos Fault (External FX API Outage + Downstream Webhook Outage)..."
CHAOS_ON=$(curl -fsS -X POST http://localhost:8000/api/v1/admin/chaos \
  -H "Content-Type: application/json" \
  -d '{"simulate_fx_outage": true, "simulate_webhook_outage": true}')
printf "\n[STEP 2] Chaos Mode Activated:\n%s\n" "${CHAOS_ON}" >> "${REPORT_LOG}"

echo "3. Triggering 3 FX synchronization cycles to trip Circuit Breaker and populate Redis DLQ..."
for _ in 1 2 3; do
  curl -fsS -X POST http://localhost:8000/api/v1/rates/sync >/dev/null
done
DEGRADED_HEALTH=$(curl -fsS http://localhost:8000/health/ready)
DLQ_STATUS=$(curl -fsS http://localhost:8000/api/v1/admin/dlq)
printf "\n[STEP 3] Degraded Readiness & Circuit Breaker State (Expected: OPEN, DLQ > 0):\n%s\n" "${DEGRADED_HEALTH}" >> "${REPORT_LOG}"
printf "\n[STEP 3b] Redis Dead-Letter Queue (DLQ) Backlog Snapshot:\n%s\n" "${DLQ_STATUS}" >> "${REPORT_LOG}"

echo "4. Verifying business continuity during outage (Recording EUR expense using LKG Fallback rate)..."
EXPENSE_OUTAGE=$(curl -fsS -X POST http://localhost:8000/api/v1/expenses \
  -H "Content-Type: application/json" \
  -d '{"budget_id": 1, "description": "DR Drill Cloud Failover Capacity", "category": "disaster-recovery", "original_amount": 180.0, "original_currency": "EUR"}')
printf "\n[STEP 4] Expense Recorded During Upstream FX Outage (rate_was_stale=True):\n%s\n" "${EXPENSE_OUTAGE}" >> "${REPORT_LOG}"

echo "5. Restoring upstream health and executing Redis DLQ Replay self-healing procedure..."
curl -fsS -X POST http://localhost:8000/api/v1/admin/chaos \
  -H "Content-Type: application/json" \
  -d '{"simulate_fx_outage": false, "simulate_webhook_outage": false}' >/dev/null
REPLAY_RES=$(curl -fsS -X POST http://localhost:8000/api/v1/admin/dlq/replay)
RECOVERED_HEALTH=$(curl -fsS http://localhost:8000/health/ready)
printf "\n[STEP 5] DLQ Replay Result:\n%s\n" "${REPLAY_RES}" >> "${REPORT_LOG}"
printf "\n[STEP 5b] Post-Recovery Readiness State (Expected: CLOSED, DLQ = 0):\n%s\n" "${RECOVERED_HEALTH}" >> "${REPORT_LOG}"

echo "6. Executing PostgreSQL Database Backup & Point-in-Time Restore Drill..."
BACKUP_FILE="${EVIDENCE_DIR}/pg_backup_snapshot.sql"
docker exec fxguard-postgres pg_dump -U fxguard -d fxguard --clean --if-exists > "${BACKUP_FILE}"

docker exec fxguard-postgres psql -U fxguard -d fxguard -c "DELETE FROM expenses;" >/dev/null
cat "${BACKUP_FILE}" | docker exec -i fxguard-postgres psql -U fxguard -d fxguard >/dev/null

echo "7. Capturing Prometheus SLI/SLO metrics snapshot..."
curl -fsS http://localhost:8000/metrics > "${EVIDENCE_DIR}/prometheus_metrics_snapshot.txt"

echo "Recovery drill completed successfully! Evidence written to ${REPORT_LOG}"
