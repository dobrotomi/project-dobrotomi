# Megfigyelhetőség (Observability), Metrikák, Naplózás, Dashboard és SLI/SLO Keretrendszer

Ez a dokumentum az **FxGuard** megfigyelhetőségi architektúráját, a definiált **Service Level Indicator (SLI)** és **Service Level Objective (SLO)** célokat, az **Error Budget** számítást, valamint a Prometheus riasztási szabályokat és a Grafana dashboardot mutatja be.

---

## 1. SLI / SLO Definíciók és Error Budget Politika

| Szolgáltatási Szint Mutató (SLI) | PromQL Mérőszám (Recording Rule / Query) | SLO Célkitűzés (30 napos ablak) | Error Budget (Hibakeret) | Riasztási Szabály ([prometheus-rules.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/monitoring/prometheus-rules.yaml)) |
| :--- | :--- | :---: | :---: | :--- |
| **SLI 1: HTTP Rendelkezésre állás (Availability)** | `1 - (sum(rate(fxguard_http_requests_total{status=~"5.."}[5m])) / sum(rate(fxguard_http_requests_total[5m])))` | **$\ge 99.5\%$** sikeres (nem `5xx`) kérés | **$0.5\%$** (~$216\text{ perc/hó}$ kiesés vagy $5\text{ db }5\text{xx} / 1000$ kérés) | `FxGuardHighErrorRateSLOBreach` (ha 2 percen át $< 99.5\%$) |
| **SLI 2: API Válaszidő (Latency $p95$)** | `histogram_quantile(0.95, sum(rate(fxguard_http_request_duration_seconds_bucket[5m])) by (le))` | **$p95 < 250\text{ ms}$** ($0.25\text{ s}$) | A kérések legfeljebb **$5\%$-a** haladhatja meg a $250\text{ ms}$-ot | `FxGuardHighLatencyP95SLOBreach` (ha 3 percen át $> 0.25\text{ s}$) |
| **SLI 3: Riasztási Csatorna Megbízhatóság & DLQ Ürítés** | `fxguard_dlq_depth` és `fxguard_circuit_breaker_state` | **DLQ mélység $= 0$** $15$ percen belül (100%-os végleges kézbesítés DLQ replay-jel) | Legfeljebb $15$ percnyi kézbesítetlen riasztás a Redis DLQ-ban | `FxGuardDeadLetterQueueBacklog` (`fxguard_dlq_depth > 0` 2 percen túl) & `FxGuardCircuitBreakerOpen` |

### Error Budget Operatív Szabályzat
- Amíg a 30 napos **Error Budget** kihasználtsága $< 100\%$, a csapat szabadon végezhet funkcionális kiadásokat (`cd-release.yml` -> ArgoCD sync).
- Ha az Error Budget kimerül (vagy a `FxGuardHighErrorRateSLOBreach` kritikus riasztás tüzel), **feature freeze** lép életbe: azonnali rollback (`helm rollback` / GitOps revert) szükséges, és csak a megbízhatósági javítások engedélyezettek.

---

## 2. Egyedi Prometheus Metrikák Katalógusa ([observability.py](file:///d:/DevOps/projekt-dobrotomi/app/observability.py))

Az alkalmazás a `/metrics` végponton az alábbi egyedi Prometheus metrikákat szolgáltatja:

1. **`fxguard_http_requests_total{method, endpoint, status}`** (`Counter`): HTTP forgalom és hibakódok megoszlása.
2. **`fxguard_http_request_duration_seconds_bucket{method, endpoint, le}`** (`Histogram`): Válaszidő-eloszlás ($5\text{ ms}$-tól $5\text{ s}$-ig) a $p50, p95, p99$ percentilisek számításához.
3. **`fxguard_fx_sync_total{outcome}`** (`Counter`): EKB árfolyam-szinkronizációk száma kimenetel szerint (`outcome="success"` vs `outcome="fallback"`).
4. **`fxguard_circuit_breaker_state`** (`Gauge`): Külső FX API Circuit Breaker állapota (`0 = CLOSED/Healthy`, `1 = OPEN/Degraded LKG Fallback`, `2 = HALF_OPEN`).
5. **`fxguard_exchange_rate{base_currency, target_currency}`** (`Gauge`): Aktuális devizaárfolyamok (`EUR/HUF`, `EUR/USD`, `EUR/GBP`, `EUR/CHF`).
6. **`fxguard_dlq_depth`** (`Gauge`): A Redis Dead-Letter Queue-ban (`fxguard:alerts:dlq`) várakozó sikertelen riasztások aktuális száma.
7. **`fxguard_alerts_triggered_total{rule_type, status}`** (`Counter`): Kiváltott riasztások száma szabálytípus és kézbesítési életciklus szerint (`SENT`, `FAILED_DLQ`, `REPLAYED`).
8. **`fxguard_budget_utilization_ratio{budget_id, budget_name, currency}`** (`Gauge`): Költségkeretek aktuális kihasználtsági aránya ($0.0 - 1.0+$).

---

## 3. Struktúrált JSON Naplózás és Korreláció

Az alkalmazás minden naplóbejegyzést gépi feldolgozásra (Loki / ELK / CloudWatch) kész **struktúrált JSON** formátumban ír a standard kimenetre (`stdout`). Az `observability_middleware` minden bejövő HTTP kéréshez hozzárendel egy `X-Request-ID` fejlécet (vagy továbbítja a hívó által küldöttet), amely a `ContextVar` segítségével minden naplósorban megjelenik:

```json
{
  "timestamp": "2026-11-20T17:15:00.123456+00:00",
  "level": "WARNING",
  "logger": "app.services.fx_provider",
  "message": "Circuit Breaker tripped to OPEN (failures=3, threshold=3)",
  "request_id": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "module": "fx_provider"
}
```

---

## 4. Grafana Dashboard ([grafana-dashboard.json](file:///d:/DevOps/projekt-dobrotomi/deploy/monitoring/grafana-dashboard.json))

A `docker compose up -d` indításakor a Grafana (`http://localhost:3000`, belépés: `admin` / `fxguard_admin`, vagy anonim Viewer módban) automatikusan betölti a Prometheus adatforrást és az **FxGuard SRE, SLI/SLO & FinOps Observability Dashboard** vezérlőpultot, amely 6 fő panelt tartalmaz:
1. **SLI 1: HTTP Availability (%)** – Színkódolt küszöbökkel ($<99.0\%$ piros, $\ge 99.5\%$ zöld).
2. **SLI 2: HTTP p95 Latency (s)** – Valós idejű $p95$ válaszidő ($>0.25\text{ s}$ piros).
3. **External FX Circuit Breaker State** – Állapotjelző (`CLOSED`, `OPEN`, `HALF_OPEN`).
4. **SLI 3: Redis Dead-Letter Queue (DLQ) Depth** – Várakozó hibás riasztások száma.
5. **HTTP Request Rate by Endpoint & Status (RED Metrics)** – Idősoros forgalom és hibakódok.
6. **FX Synchronization & Alert Delivery Outcomes** – Sikeres vs. Fallback árfolyam-szinkronizációk és `SENT` / `FAILED_DLQ` / `REPLAYED` riasztások idősora.
