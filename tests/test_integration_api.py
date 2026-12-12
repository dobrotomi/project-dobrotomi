"""End-to-end integration tests covering the 3 documented user & recovery flows."""

from fastapi.testclient import TestClient


def test_health_and_metrics_endpoints(client: TestClient) -> None:
    """Verify Kubernetes liveness/readiness probes and Prometheus `/metrics` endpoint."""
    live = client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"
    assert "X-Request-ID" in live.headers

    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "fxguard_http_requests_total" in metrics.text
    assert "fxguard_circuit_breaker_state" in metrics.text


def test_user_flow_1_multicurrency_budget_and_expense(client: TestClient) -> None:
    """User Flow 1: Seed rates, create a HUF budget, record EUR and USD expenses, and verify conversion."""
    seed_res = client.post("/api/v1/admin/seed")
    assert seed_res.status_code == 200
    assert seed_res.json()["seeded"] is True

    budget_res = client.post(
        "/api/v1/budgets",
        json={
            "name": "Production Kubernetes Cluster",
            "base_currency": "HUF",
            "monthly_limit": 200000.0,
            "alert_threshold_pct": 75.0,
        },
    )
    assert budget_res.status_code == 201
    budget_id = budget_res.json()["id"]

    # Record EUR expense (400 EUR * ~408.5 HUF/EUR = ~163,400 HUF -> 81.7% utilization > 75% threshold)
    exp_res = client.post(
        "/api/v1/expenses",
        json={
            "budget_id": budget_id,
            "description": "Cloud Load Balancer & Worker Nodes",
            "category": "compute",
            "original_amount": 400.0,
            "original_currency": "EUR",
        },
    )
    assert exp_res.status_code == 201
    exp_data = exp_res.json()
    assert exp_data["applied_rate"] > 350.0
    assert exp_data["converted_amount"] == round(400.0 * exp_data["applied_rate"], 2)

    # Check budget utilization and verify automatic threshold alert was triggered
    summary = client.get(f"/api/v1/budgets/{budget_id}").json()
    assert summary["utilization_pct"] > 75.0
    assert summary["is_over_threshold"] is True

    events = client.get("/api/v1/alerts/events").json()
    assert any(e["rule_type"] == "BUDGET_THRESHOLD" for e in events)


def test_user_flow_2_volatility_and_fx_alert_rules(client: TestClient) -> None:
    """User Flow 2: Compute EUR/HUF volatility analytics and evaluate custom FX threshold alert rules."""
    client.post("/api/v1/admin/seed")

    vol_res = client.get("/api/v1/rates/volatility?base_currency=EUR&target_currency=HUF")
    assert vol_res.status_code == 200
    vol_data = vol_res.json()
    assert vol_data["sample_count"] >= 10
    assert vol_data["mean_rate"] > 400.0
    assert vol_data["std_dev"] > 0.0

    rule_res = client.post(
        "/api/v1/alerts/rules",
        json={
            "name": "EUR/HUF Above 400 Alert",
            "rule_type": "FX_RATE_ABOVE",
            "base_currency": "EUR",
            "target_currency": "HUF",
            "threshold_value": 400.0,
            "webhook_url": "http://localhost:8000/api/v1/internal/webhook-sink",
        },
    )
    assert rule_res.status_code == 201


def test_user_flow_3_chaos_circuit_breaker_and_dlq_recovery(client: TestClient) -> None:
    """User Flow 3 (Failure & Recovery Path): Inject FX + Webhook outage, trip Circuit Breaker, queue to DLQ, then replay."""
    client.post("/api/v1/admin/seed")

    # 1. Activate Chaos Mode (both external FX API outage and downstream Webhook outage)
    chaos_on = client.post(
        "/api/v1/admin/chaos",
        json={"simulate_fx_outage": True, "simulate_webhook_outage": True},
    )
    assert chaos_on.status_code == 200
    assert chaos_on.json()["simulate_fx_outage"] is True
    assert chaos_on.json()["simulate_webhook_outage"] is True

    # 2. Trigger 3 sync attempts -> trips Circuit Breaker to OPEN, activates LKG fallback, and routes failed alerts to DLQ
    for _ in range(3):
        sync_res = client.post("/api/v1/rates/sync")
        assert sync_res.status_code == 200
        assert sync_res.json()["sync"]["stale"] is True

    ready_degraded = client.get("/health/ready").json()
    assert ready_degraded["circuit_breaker"] == "OPEN"
    assert ready_degraded["dlq_depth"] >= 1

    # Verify expense recording STILL works during upstream FX outage using LKG fallback rate
    budgets = client.get("/api/v1/budgets").json()
    exp_during_outage = client.post(
        "/api/v1/expenses",
        json={
            "budget_id": budgets[0]["id"],
            "description": "Emergency Failover DNS Service",
            "category": "resiliency",
            "original_amount": 50.0,
            "original_currency": "EUR",
        },
    )
    assert exp_during_outage.status_code == 201
    assert exp_during_outage.json()["rate_was_stale"] is True

    # 3. Inspect DLQ backlog
    dlq_before = client.get("/api/v1/admin/dlq").json()
    assert dlq_before["dlq_depth"] >= 1

    # 4. Disable Chaos Mode (restore downstream services) and execute DLQ Replay recovery procedure
    chaos_off = client.post(
        "/api/v1/admin/chaos",
        json={"simulate_fx_outage": False, "simulate_webhook_outage": False},
    )
    assert chaos_off.status_code == 200
    assert chaos_off.json()["circuit_breaker_state"] == "CLOSED"

    replay_res = client.post("/api/v1/admin/dlq/replay")
    assert replay_res.status_code == 200
    replay_data = replay_res.json()
    assert replay_data["replayed_count"] >= 1
    assert replay_data["remaining_dlq_depth"] == 0

    # Verify AlertEvent audit records transitioned to REPLAYED
    events = client.get("/api/v1/alerts/events").json()
    assert any(e["status"] == "REPLAYED" for e in events)
