# FxGuard – Rendszerarchitektúra és Tervezési Dokumentáció

> [!NOTE]
> Ez a dokumentum a **Felhő és DevOps alapok (MSc)** egyéni projektmunka architektúráját, a nem-triviális üzleti és rendszertechnikai folyamatokat, valamint a **legalább három dokumentált felhasználói folyamatot (köztük a hiba- és helyreállítási útvonalat)** tartalmazza.

---

## 1. Üzleti Probléma és Rendszer-hatókör (Miért nem egyszerű CRUD?)

A modern felhős és DevOps csapatok kiadásai (FinOps) több devizában jelentkeznek (pl. AWS/GCP számlák `USD`-ben, európai adatközpontok `EUR`-ban, míg a vállalati költségkeret és elszámolás `HUF`-ban történik). Egy egyszerű CRUD alkalmazás nem tudja kezelni a következő valós elosztott rendszertechnikai kihívásokat, amelyeket az **FxGuard** megvalósít:

1. **Külső integráció és Hibatűrés (Circuit Breaker + LKG Fallback):** Az alkalmazás az Európai Központi Bank (EKB / Frankfurter API) árfolyamait szinkronizálja. Ha a külső szolgáltató lassú vagy nem elérhető (`HTTP 5xx` / timeout), a költségrögzítés **nem állhat le**. A beépített [fx_provider.py](file:///d:/DevOps/projekt-dobrotomi/app/services/fx_provider.py) **Circuit Breaker** állapotgépet (`CLOSED -> OPEN -> HALF_OPEN`) és többszintű **Last-Known-Good (LKG) Fallbacket** (Redis LKG cache -> PostgreSQL historikus árfolyam) valósít meg.
2. **Statisztikai és Kockázatelemző Feldolgozás (Volatility & Exposure Engine):** A rendszer nem csupán tárolja az adatokat, hanem az [analytics.py](file:///d:/DevOps/projekt-dobrotomi/app/services/analytics.py) modulban idősoros mozgóátlagot, szórást ($\sigma$), százalékos volatilitást és trendirányt (`UPWARD`, `DOWNWARD`, `STABLE`) számol, valamint folyamatosan értékeli a költségkeretek devizakitettségét.
3. **Aszinkron Riasztás és Öngyógyító Dead-Letter Queue (DLQ):** A háttérben futó [worker.py](file:///d:/DevOps/projekt-dobrotomi/app/worker.py) és az [alerting.py](file:///d:/DevOps/projekt-dobrotomi/app/services/alerting.py) kiértékeli az árfolyam- és költségkeret-szabályokat. Ha a riasztási webhook célpont nem érhető el, az esemény nem vész el: a **Redis Dead-Letter Queue (`fxguard:alerts:dlq`)** listába kerül `FAILED_DLQ` státusszal, ahonnan a hiba elhárulása után automatikusan vagy adminisztratív paranccsal (`/api/v1/admin/dlq/replay`) veszteségmentesen újrakézbesíthető (`REPLAYED`).

---

## 2. Komponens- és Konténerarchitektúra

```mermaid
flowchart TB
    subgraph ClientLayer["Belépési Pontok"]
        Browser["Böngésző / FinOps Dashboard UI (/)"]
        APIClient["REST API Kliens / Swagger (/api/v1/*)"]
    end

    subgraph K8sNamespace["Kubernetes Namespace (fxguard-dev / fxguard-prod)"]
        Ingress["Nginx Ingress Controller"]
        API["fx-api Deployment\n(FastAPI + Uvicorn, non-root UID 10001)"]
        Worker["fx-worker Deployment\n(Async FX Sync & DLQ Processor)"]
        PG[("PostgreSQL 16 StatefulSet\n(Tartós üzleti és audit adattár)")]
        Redis[("Redis 7 Deployment\n(FX Cache + LKG Snapshot + Alert DLQ)")]
    end

    subgraph External["Külső Integráció"]
        ECB["EKB / Frankfurter FX API\n(https://api.frankfurter.app)"]
        Webhook["Riasztási Webhook Fogadó"]
    end

    subgraph Observability["Megfigyelhetőség (SRE Stack)"]
        Prom["Prometheus\n(SLI/SLO Recording & Alert Rules)"]
        Grafana["Grafana\n(RED + FinOps + SLO Dashboard)"]
    end

    Browser -->|HTTP| Ingress
    APIClient -->|HTTP| Ingress
    Ingress --> API
    API -->|SQLAlchemy 2.0| PG
    API -->|Cache & DLQ Read/Write| Redis
    API -->|Circuit Breaker + Fallback| ECB
    API -->|Webhook POST| Webhook

    Worker -->|Periodic Sync & Rule Eval| PG
    Worker -->|DLQ Auto-Replay & Cache| Redis
    Worker -->|Circuit Breaker| ECB
    Worker -->|Retry Delivery| Webhook

    Prom -->|Scrape /metrics| API
    Grafana -->|PromQL| Prom
```

### Adatmodell ([models.py](file:///d:/DevOps/projekt-dobrotomi/app/models.py))
- **`Budget`**: Költséghely (`name`, `base_currency`, `monthly_limit`, `alert_threshold_pct`).
- **`Expense`**: Többvalutás kiadás (`budget_id`, `original_amount`, `original_currency`, `applied_rate`, `converted_amount`, `rate_was_stale`).
- **`ExchangeRate`**: Idősoros árfolyam-megfigyelések (`base_currency`, `target_currency`, `rate`, `source`, `fetched_at`).
- **`AlertRule`**: Küszöbszabályok (`FX_RATE_ABOVE`, `FX_RATE_BELOW`, `BUDGET_THRESHOLD`).
- **`AlertEvent`**: Riasztási audit napló (`status`: `SENT`, `FAILED_DLQ`, `REPLAYED`, `error_detail`, `replayed_at`).

---

## 3. Dokumentált Felhasználói Folyamatok (User & Recovery Flows)

### 1. Folyamat: Többvalutás Költségkeret- és Kiadáskezelés Automatikus Konverzióval (Happy Path)

1. A felhasználó létrehoz egy költségkeretet (`POST /api/v1/budgets`), például `500 000 HUF` havi limittel és `80%`-os riasztási küszöbbel.
2. A felhasználó rögzít egy `EUR` vagy `USD` alapú felhős számlát (`POST /api/v1/expenses`).
3. Az `fx-api` lekéri az aktuális keresztárfolyamot a Redis gyorsítótárból (vagy cache-miss esetén szinkronizál az EKB API-val), átváltja az összeget a költségkeret bázisdevizájára (`HUF`), és elmenti a tranzakciót a PostgreSQL adatbázisba.
4. Az `analytics.py` újraszámolja a költségkeret kihasználtságát, frissíti a `fxguard_budget_utilization_ratio` Prometheus metrikát, és ha a költés átlépte a `80%`-os küszöböt, azonnal riasztási eseményt vált ki.

```mermaid
sequenceDiagram
    actor User as Felhasználó
    participant API as fx-api
    participant Redis as Redis Cache
    participant PG as PostgreSQL
    participant Alert as AlertingService

    User->>API: POST /api/v1/expenses (400 EUR -> Budget #1 HUF)
    API->>Redis: GET fxguard:rates:EUR
    Redis-->>API: 1 EUR = 408.50 HUF (stale=False)
    API->>PG: INSERT INTO expenses (converted=163400 HUF)
    API->>PG: SELECT SUM(converted_amount) FROM expenses
    PG-->>API: Kihasználtság: 81.7% (> 80% threshold)
    API->>Alert: trigger_alert(BUDGET_THRESHOLD, 81.7%)
    Alert->>PG: INSERT INTO alert_events (status='SENT')
    API-->>User: 201 Created (ExpenseResponse)
```

---

### 2. Folyamat: Háttérbeli Árfolyam-szinkronizáció, Volatilitás-elemzés és Küszöb-riasztás

1. Az `fx-worker` periódusonként (vagy a felhasználó a `POST /api/v1/rates/sync` végponton) lekéri a legfrissebb `EUR`, `USD`, `HUF`, `GBP`, `CHF` árfolyamokat.
2. Az új árfolyamok bekerülnek a PostgreSQL `exchange_rates` idősoros táblába, a Redis gyorsítótárba (`TTL=300s`), valamint a hosszú élettartamú `fxguard:rates:lkg:EUR` (Last-Known-Good) kulcsba.
3. A `GET /api/v1/rates/volatility?base_currency=EUR&target_currency=HUF` végpont az utolsó $N$ megfigyelésből kiszámítja a mozgóátlagot, a szórást ($\sigma$), a százalékos volatilitást és a trendet.
4. Az `AlertingService.evaluate_all_rules()` összeveti az aktuális árfolyamot az aktív `AlertRule` szabályokkal (pl. `EUR/HUF > 405`), és riasztást küld.

---

### 3. Folyamat (Hiba- és Helyreállítási Útvonal): Külső Szolgáltató Kiesése, Circuit Breaker, LKG Fallback és Redis DLQ Replay

Ez a folyamat bizonyítja a rendszer **hibatűrését (Resiliency)** és **öngyógyító képességét (Self-Healing)**:

1. **Hiba bekövetkezése / Chaos Injection (`POST /api/v1/admin/chaos`):** A külső árfolyam API és/vagy a riasztási webhook célpont elérhetetlenné válik (`simulate_fx_outage=true`, `simulate_webhook_outage=true`).
2. **Circuit Breaker & Graceful Degradation:**
   - 3 egymást követő sikertelen külső API hívás után a `CircuitBreaker` átbillen `OPEN` állapotba (`fxguard_circuit_breaker_state = 1`).
   - A további kérések nem várnak timeout-ra (Fast-Fail), hanem azonnal a Redis/PostgreSQL **Last-Known-Good (LKG)** árfolyamát adják vissza `stale=True` jelöléssel.
   - **Üzleti folytonosság:** A felhasználók a külső szolgáltató teljes kiesése alatt is tudnak új költségeket rögzíteni (`rate_was_stale: true` audit jelöléssel).
3. **Dead-Letter Queue (DLQ) Izoláció:**
   - Amikor a riasztási webhook kézbesítése meghiúsul, az `AlertingService` az eseményt `FAILED_DLQ` státusszal menti a PostgreSQL-be, a teljes payloadot pedig beteszi a Redis `fxguard:alerts:dlq` listába (`fxguard_dlq_depth > 0`).
4. **Helyreállítás (Self-Healing / DLQ Replay):**
   - Amikor a külső hiba megszűnik, az `fx-worker` automatikusan (vagy az operátor a `POST /api/v1/admin/dlq/replay` végponttal) kiüríti a Redis DLQ-t, újraküldi a riasztásokat, és az adatbázisban `REPLAYED` státuszra + `replayed_at` időbélyegre frissíti az eseményeket (`fxguard_dlq_depth = 0`).

```mermaid
sequenceDiagram
    actor Ops as Operátor / Worker
    participant API as fx-api / fx-worker
    participant CB as CircuitBreaker
    participant Redis as Redis (LKG & DLQ)
    participant PG as PostgreSQL

    Note over Ops,PG: 1. Fázis: Külső API és Webhook Hiba (Degraded Mode)
    Ops->>API: POST /api/v1/rates/sync (Outage Active)
    API->>CB: record_failure() -> State = OPEN (metric=1)
    API->>Redis: GET fxguard:rates:lkg:EUR (Fallback)
    Redis-->>API: LKG Árfolyamok (stale=True)
    API->>Redis: RPUSH fxguard:alerts:dlq (Sikertelen riasztás mentése)
    API->>PG: INSERT alert_events (status='FAILED_DLQ')

    Note over Ops,PG: 2. Fázis: Helyreállítás (DLQ Replay)
    Ops->>API: POST /api/v1/admin/dlq/replay
    API->>Redis: LPOP fxguard:alerts:dlq
    API->>PG: UPDATE alert_events SET status='REPLAYED'
    API-->>Ops: 200 OK (replayed_count=3, remaining_dlq_depth=0)
```

---

## 4. Architektúra Döntések (ADR-ek)

A részletes technológiai és architektúra-döntéseket külön ADR (Architecture Decision Record) dokumentumok rögzítik:
- [ADR-001: Alkalmazás Stack – Python FastAPI, PostgreSQL és Redis (Dual Cache + DLQ)](file:///d:/DevOps/projekt-dobrotomi/docs/adr/001-application-stack-and-redis-dlq.md)
- [ADR-002: Infrastruktúra, Deklaratív Telepítés és GitOps – Terraform, Helm és ArgoCD](file:///d:/DevOps/projekt-dobrotomi/docs/adr/002-iac-helm-and-gitops-argocd.md)
- [ADR-003: SecOps, SBOM, Titokkezelés és Megfigyelhetőség (SLI/SLO)](file:///d:/DevOps/projekt-dobrotomi/docs/adr/003-secops-sbom-and-sre-observability.md)
