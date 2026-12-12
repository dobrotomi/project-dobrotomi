# AI-Audit: Az AI-Támogatott Munkafolyamat Szakmai Ellenőrzése (4 pont)

> [!IMPORTANT]
> Ez a dokumentum a **„4 P • AI-AUDIT: elfogadott + elutasított javaslat bizonyítékkal”** követelményt teljesíti. Bemutatja a generatív AI-asszisztenssel közös munka során **elfogadott** és **elutasított/javított** technikai javaslatokat, valamint az ezeket alátámasztó konkrét **automatizált bizonyítékokat**.

---

## 1. Elfogadott AI-javaslatok (Accepted Proposals + Bizonyíték)

Az alábbi AI-javaslatokat mérnöki áttekintés után elfogadtuk és beépítettük a rendszerbe, mert illeszkedtek az egyfős üzemeltethetőséghez és a 60 pontos követelményrendszerhez:

| # | Elfogadott AI-javaslat | Mérnöki indoklás | Ellenőrzött bizonyíték |
| :-: | :--- | :--- | :--- |
| **A1** | **Redis kettős szerepkör (LKG Cache + Dead-Letter Queue)** | Külön Kafka/RabbitMQ klaszter helyett a meglévő Redis `RPUSH`/`LPOP` műveleteivel atomi DLQ-t és LKG gyorsítótárat valósítottunk meg ([ADR-001](file:///d:/DevOps/projekt-dobrotomi/docs/adr/001-application-stack-and-redis-dlq.md)). | [app/services/alerting.py](file:///d:/DevOps/projekt-dobrotomi/app/services/alerting.py) és a lefutott Chaos+DLQ teszt ([recovery_drill_evidence.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/recovery_drill_evidence.txt): `dlq_depth: 3 -> replayed_count: 3 -> remaining_dlq_depth: 0`). |
| **A2** | **Egységes multi-stage container image az API-hoz és a Workerhez** | Ugyanaz a Python kódbázis és [Dockerfile](file:///d:/DevOps/projekt-dobrotomi/Dockerfile) szolgálja ki az `fx-api` (`uvicorn`) és `fx-worker` (`python -m app.worker`) folyamatokat, így egyetlen SBOM-ozott artifactot kell kezelni. | [docker-compose.yml](file:///d:/DevOps/projekt-dobrotomi/docker-compose.yml), [sbom.cyclonedx.json](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/sbom.cyclonedx.json). |
| **A3** | **Környezet-specifikus Helm `values-dev.yaml` / `values-prod.yaml` szeparáció** | Ugyanaz a Helm chart kezeli a 1 replikás `DEBUG` dev környezetet és a 3 replikás, HPA-val és PDB-vel védett `prod` környezetet. | `helm lint` 0 hiba + kirenderelt manifestek: [rendered-k8s-dev.yaml](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/rendered-k8s-dev.yaml) és [rendered-k8s-prod.yaml](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/rendered-k8s-prod.yaml). |

---

## 2. Elutasított és Korrigált AI-javaslatok (Rejected Proposals + Bizonyíték)

Az AI első körös javaslatait **nem fogadtuk el automatikusan**. Az alábbi **5 konkrét AI-javaslatot elutasítottuk** biztonsági, megbízhatósági vagy szabványossági okokból, és helyettük szigorúbb mérnöki megoldást alkalmaztunk:

| # | Elutasított AI-javaslat | Miért utasítottuk el? (Kockázat) | Alkalmazott javítás és Bizonyíték |
| :-: | :--- | :--- | :--- |
| **R1** | **Root felhasználó a Dockerfile-ban és `securityContext` nélküli Helm Pod** | Konténer-kitörés esetén `root` jogosultságot adna a host felé; sérti a minimális jogosultság elvét (SecOps). | **Javítás:** Dedikált `UID 10001` (`appuser`) a [Dockerfile](file:///d:/DevOps/projekt-dobrotomi/Dockerfile)-ban, valamint `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `capabilities: drop: [ALL]` az [api-deployment.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/helm/fxguard/templates/api-deployment.yaml)-ben.<br>**Bizonyíték:** [rendered-k8s-prod.yaml](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/rendered-k8s-prod.yaml) és [security_scan_report.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/security_scan_report.txt) (Bandit: 0 hiba). |
| **R2** | **Közvetlen `redis.Redis.from_url()` hívás fallback nélkül** | Ha a Redis szerver offline vagy hidegindításkor lassabban áll fel, a teljes API `500 Internal Server Error`-ral elszállt, rontva az Availability SLO-t. | **Javítás:** Háromszintű hibatűrés (`InMemoryRedisFallback` a [database.py](file:///d:/DevOps/projekt-dobrotomi/app/database.py)-ban + Circuit Breaker & Redis/PostgreSQL LKG fallback az [fx_provider.py](file:///d:/DevOps/projekt-dobrotomi/app/services/fx_provider.py)-ban).<br>**Bizonyíték:** `test_fx_fallback_when_chaos_outage_active` és `test_user_flow_3_chaos_circuit_breaker_and_dlq_recovery` a [pytest_coverage_report.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/pytest_coverage_report.txt)-ban (8/8 PASSED, 88.22% coverage). |
| **R3** | **Naiv PromQL `rate(5xx) / rate(total)` SLI osztás** | Alacsony vagy nulla forgalomnál `0 / 0 = NaN` értéket eredményezett, ami hibásan értékelte volna a Grafana SLI panelt. | **Javítás:** `clamp_min(sum(rate(fxguard_http_requests_total[5m])), 0.0001)` védelem a [prometheus-rules.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/monitoring/prometheus-rules.yaml)-ban.<br>**Bizonyíték:** [prometheus_metrics_snapshot.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/prometheus_metrics_snapshot.txt) + [grafana-dashboard.json](file:///d:/DevOps/projekt-dobrotomi/deploy/monitoring/grafana-dashboard.json). |
| **R4** | **GitOps CD `git push` `[skip ci]` és `git diff --quiet` nélkül** | A [cd-release.yml](file:///d:/DevOps/projekt-dobrotomi/.github/workflows/cd-release.yml) által végzett automata `values-*.yaml` commit végtelen CI/CD futási ciklust (loop) indított volna el. | **Javítás:** `[skip ci]` commit üzenet és `if ! git diff --quiet` feltétel a [cd-release.yml](file:///d:/DevOps/projekt-dobrotomi/.github/workflows/cd-release.yml) 63–68. soraiban. |
| **R5** | **Elavult `datetime.utcnow()` és túl szűk `pytest<9` pin** | Python 3.12-ben deprecation warningot adott, a `pytest 8.4.2` pedig ismert CVE-t (`PYSEC-2026-1845`) tartalmazott a `pip-audit` futtatásakor. | **Javítás:** Időzóna-tudatos `datetime.now(UTC)` minden modellben/szervizben, valamint `pytest>=9.0.3` frissítés a [pyproject.toml](file:///d:/DevOps/projekt-dobrotomi/pyproject.toml)-ban.<br>**Bizonyíték:** [pip_audit_report.json](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/pip_audit_report.json) (`No known vulnerabilities found`). |

---

## 3. Automatizált Ellenőrző Kapuk Összefoglalója

Minden változtatást 4 független automatizált kapu igazolt:
1. **Statikus elemzés és SAST/SCA:** `ruff check app tests` (0 hiba), `bandit -c pyproject.toml -r app` (0 hiba), `pip-audit` (0 ismert sérülékenység).
2. **Automatizált tesztek:** `pytest --cov=app` – **8/8 teszt PASSED, 88.22% lefedettség** ([pytest_coverage_report.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/pytest_coverage_report.txt)).
3. **IaC & Helm validáció:** `helm lint` (dev + prod: 0 hiba), `terraform fmt -check` (tiszta), `docker compose config` (valid).
4. **Élő Chaos & Recovery próba:** [scripts/verify_recovery.ps1](file:///d:/DevOps/projekt-dobrotomi/scripts/verify_recovery.ps1) + [scripts/verify_recovery.sh](file:///d:/DevOps/projekt-dobrotomi/scripts/verify_recovery.sh) ([recovery_drill_evidence.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/recovery_drill_evidence.txt)).
