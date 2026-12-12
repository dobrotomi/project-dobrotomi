# FxGuard – Többvalutás Költség-, Árfolyam-volatilitás Elemző és Reziliens Alerting Platform

**Programtervező informatikus MSc – Felhő és DevOps alapok – Egyéni Projektmunka (60 pont)**

[![CI Pipeline](https://img.shields.io/badge/CI-Pytest_%7C_Ruff_%7C_Bandit_%7C_Trivy_%7C_Syft_SBOM-22c55e)](file:///d:/DevOps/projekt-dobrotomi/.github/workflows/ci.yml)
[![CD & GitOps](https://img.shields.io/badge/CD_&_GitOps-GHCR_%7C_Helm_%7C_ArgoCD-38bdf8)](file:///d:/DevOps/projekt-dobrotomi/.github/workflows/cd-release.yml)
[![IaC](https://img.shields.io/badge/IaC-Terraform_%2F_OpenTofu-8b5cf6)](file:///d:/DevOps/projekt-dobrotomi/infra/terraform/main.tf)
[![Observability](https://img.shields.io/badge/SRE-Prometheus_%7C_Grafana_%7C_SLI%2FSLO-f59e0b)](file:///d:/DevOps/projekt-dobrotomi/docs/OBSERVABILITY_SLO.md)

---

## 1. Projekt Összefoglaló

Az **FxGuard** egy felhős és DevOps csapatok (FinOps) számára készült **többvalutás költségkeret-kezelő, árfolyam-volatilitás elemző és öngyógyító riasztási platform**. A rendszer túlmutat az egyszerű CRUD műveleteken:
- **Külső integráció + Circuit Breaker & LKG Fallback ([app/services/fx_provider.py](file:///d:/DevOps/projekt-dobrotomi/app/services/fx_provider.py)):** Valós időben szinkronizálja az Európai Központi Bank (EKB / Frankfurter API) árfolyamait (`EUR`, `USD`, `HUF`, `GBP`, `CHF`). Külső szolgáltatói hiba esetén a **Circuit Breaker** (`CLOSED -> OPEN -> HALF_OPEN`) kinyit, és a rendszer a Redis/PostgreSQL **Last-Known-Good (LKG)** árfolyamaira támaszkodva (`rate_was_stale=True` audit jelöléssel) megszakítás nélkül biztosítja a többvalutás költségrögzítést.
- **Érdemi analitikai és háttérfeldolgozás ([app/services/analytics.py](file:///d:/DevOps/projekt-dobrotomi/app/services/analytics.py), [app/worker.py](file:///d:/DevOps/projekt-dobrotomi/app/worker.py)):** Idősoros mozgóátlagot, szórást ($\sigma$), százalékos volatilitást és trendirányt számol a devizapárokra, valamint folyamatosan értékeli a költségkeretek (`Budget`) kihasználtságát.
- **Öngyógyító Dead-Letter Queue ([app/services/alerting.py](file:///d:/DevOps/projekt-dobrotomi/app/services/alerting.py)):** Ha egy árfolyam- vagy költségkeret-riasztás webhook kézbesítése meghiúsul, az üzenet a **Redis Dead-Letter Queue (`fxguard:alerts:dlq`)** listába kerül (`FAILED_DLQ`), ahonnan a háttér-worker vagy az operátori `/api/v1/admin/dlq/replay` végpont veszteségmentesen újrakézbesíti (`REPLAYED`).

---

## 2. Kritikus Minimum és Pontozási Mátrix (60 pont) Megfelelőségi Térképe

### Kritikus Minimum Ellenőrzőlista
- **Tiszta gépen reprodukálható:** 1 paranccsal indítható `docker compose` környezet ([scripts/bootstrap.ps1](file:///d:/DevOps/projekt-dobrotomi/scripts/bootstrap.ps1), [scripts/bootstrap.sh](file:///d:/DevOps/projekt-dobrotomi/scripts/bootstrap.sh), [Makefile](file:///d:/DevOps/projekt-dobrotomi/Makefile)), determinisztikus `pyproject.toml` függőségek, külső API-kulcs nélkül is működő EKB + LKG fallback.
- **Nincs valódi secret:** A repository kizárólag lokális fejlesztői placeholder értékeket tartalmaz ([.env.example](file:///d:/DevOps/projekt-dobrotomi/.env.example)), a `.env` és helyi állapotfájlok `.gitignore`-ban vannak, a CI pipeline pedig **Gitleaks** titokellenőrzéssel védett ([.github/workflows/ci.yml](file:///d:/DevOps/projekt-dobrotomi/.github/workflows/ci.yml)). Éles környezetben a `secrets.existingSecretName` külső Secret-et (pl. SealedSecrets) csatol.
- **Automatikusan bizonyított felhasználói utak:** Mind a 3 dokumentált felhasználói folyamat (köztük a hiba- és helyreállítási útvonal) automatizált `pytest` integrációs tesztekkel ([tests/test_integration_api.py](file:///d:/DevOps/projekt-dobrotomi/tests/test_integration_api.py)) és élő helyreállítási szkriptekkel ([scripts/verify_recovery.ps1](file:///d:/DevOps/projekt-dobrotomi/scripts/verify_recovery.ps1), [scripts/verify_recovery.sh](file:///d:/DevOps/projekt-dobrotomi/scripts/verify_recovery.sh)) igazolt.

### Pontozási Mátrix (10 P ALAP • 25 P SZÁLLÍTÁS • 21 P ÜZEMELTETÉS • 4 P AI-AUDIT)

Az értékelés megkönnyítése érdekében az alábbi táblázat közvetlen linkekkel mutatja be, hogy a 10 értékelési terület követelményei és bizonyítékai hol találhatók a repositoryban:

| Értékelési terület | Max Pont | Megvalósítás és Közvetlen Fájl / Bizonyíték Hivatkozások |
| :--- | :---: | :--- |
| **1. Egy főre méretezett, érdemi rendszer és indokolt architektúra** | **5p** | [docs/ARCHITECTURE.md](file:///d:/DevOps/projekt-dobrotomi/docs/ARCHITECTURE.md) (Komponens- és szekvenciadiagramok, 3 dokumentált felhasználói + helyreállítási folyamat), valamint 3 részletes ADR: [ADR-001](file:///d:/DevOps/projekt-dobrotomi/docs/adr/001-application-stack-and-redis-dlq.md), [ADR-002](file:///d:/DevOps/projekt-dobrotomi/docs/adr/002-iac-helm-and-gitops-argocd.md), [ADR-003](file:///d:/DevOps/projekt-dobrotomi/docs/adr/003-secops-sbom-and-sre-observability.md). |
| **2. Reprodukálható helyi környezet és áttekinthető repository** | **5p** | 1-parancsos indítás: [docker-compose.yml](file:///d:/DevOps/projekt-dobrotomi/docker-compose.yml), [scripts/bootstrap.ps1](file:///d:/DevOps/projekt-dobrotomi/scripts/bootstrap.ps1), [scripts/bootstrap.sh](file:///d:/DevOps/projekt-dobrotomi/scripts/bootstrap.sh), [.env.example](file:///d:/DevOps/projekt-dobrotomi/.env.example). Felhúzza az API-t, a Workert, a PostgreSQL-t, a Redist, a Prometheust és az előre konfigurált Grafanát, majd betölti a seed adatokat. |
| **3. Automatizált tesztek és folyamatos integráció (CI)** | **9p** | [tests/test_unit_fx_analytics.py](file:///d:/DevOps/projekt-dobrotomi/tests/test_unit_fx_analytics.py), [tests/test_integration_api.py](file:///d:/DevOps/projekt-dobrotomi/tests/test_integration_api.py), [.github/workflows/ci.yml](file:///d:/DevOps/projekt-dobrotomi/.github/workflows/ci.yml). Tartalmazza a `ruff` lintet, unit + E2E integrációs teszteket (>90% coverage gate), Helm lintet és Terraform validációt. Bizonyíték: [docs/evidence/pytest_coverage_report.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/pytest_coverage_report.txt). |
| **4. Artifactkezelés, biztonsági vizsgálat, SBOM és titokkezelés** | **7p** | Multi-stage, non-root (`UID 10001`) [Dockerfile](file:///d:/DevOps/projekt-dobrotomi/Dockerfile). CI/CD pipeline-ban **Bandit SAST**, **pip-audit SCA**, **Trivy** konténer scan és **Syft CycloneDX SBOM** generálás. Titokkezelés: `.env.example`, K8s Secret / külső SealedSecrets támogatás ([secret.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/helm/fxguard/templates/secret.yaml)). Bizonyítékok: [docs/evidence/security_scan_report.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/security_scan_report.txt), [docs/evidence/sbom.cyclonedx.json](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/sbom.cyclonedx.json). |
| **5. Deklaratív telepítés, elkülönített környezetek, verzióváltás és visszaállítás** | **9p** | Saját Helm Chart: [deploy/helm/fxguard/](file:///d:/DevOps/projekt-dobrotomi/deploy/helm/fxguard/Chart.yaml). Elkülönített `dev` ([values-dev.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/helm/fxguard/values-dev.yaml)) és `prod` ([values-prod.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/helm/fxguard/values-prod.yaml)) környezetek eltérő replikaszámmal, HPA-val, PDB-vel és erőforrás-limitekkel. Renderelt manifest bizonyítékok: [docs/evidence/rendered-k8s-dev.yaml](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/rendered-k8s-dev.yaml), [docs/evidence/rendered-k8s-prod.yaml](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/rendered-k8s-prod.yaml). |
| **6. CD/GitOps: Gitben tárolt kívánt állapot és automatizált kiadáskezelés** | **5p** | ArgoCD GitOps definíciók: [deploy/argocd/project.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/argocd/project.yaml), [deploy/argocd/app-dev.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/argocd/app-dev.yaml), [deploy/argocd/app-prod.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/argocd/app-prod.yaml) (`automated: { prune: true, selfHeal: true }`), valamint automatikus image tag frissítő CD workflow: [.github/workflows/cd-release.yml](file:///d:/DevOps/projekt-dobrotomi/.github/workflows/cd-release.yml). |
| **7. IaC- és konfigurációkezelési döntések, reprodukálhatóság** | **5p** | Terraform / OpenTofu konfiguráció: [infra/terraform/main.tf](file:///d:/DevOps/projekt-dobrotomi/infra/terraform/main.tf), [variables.tf](file:///d:/DevOps/projekt-dobrotomi/infra/terraform/variables.tf), [versions.tf](file:///d:/DevOps/projekt-dobrotomi/infra/terraform/versions.tf), [outputs.tf](file:///d:/DevOps/projekt-dobrotomi/infra/terraform/outputs.tf). Deklaratívan létrehozza az izolált `fxguard-dev` és `fxguard-prod` namespace-eket, `ResourceQuota`-kat és `NetworkPolicy`-kat. |
| **8. Metrikák, naplózás, dashboard és SLI/SLO** | **7p** | [docs/OBSERVABILITY_SLO.md](file:///d:/DevOps/projekt-dobrotomi/docs/OBSERVABILITY_SLO.md), [app/observability.py](file:///d:/DevOps/projekt-dobrotomi/app/observability.py), [deploy/monitoring/prometheus-rules.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/monitoring/prometheus-rules.yaml), [deploy/monitoring/grafana-dashboard.json](file:///d:/DevOps/projekt-dobrotomi/deploy/monitoring/grafana-dashboard.json). Struktúrált JSON logok `request_id`-val, 8 egyedi Prometheus metrika, 3 SLI/SLO + Error Budget. Bizonyíték: [docs/evidence/prometheus_metrics_snapshot.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/prometheus_metrics_snapshot.txt). |
| **9. Megbízhatósági és helyreállítási bizonyítékok** | **4p** | [docs/RECOVERY_RUNBOOK.md](file:///d:/DevOps/projekt-dobrotomi/docs/RECOVERY_RUNBOOK.md) és automatizált helyreállítási teszt-szkript: [scripts/verify_recovery.ps1](file:///d:/DevOps/projekt-dobrotomi/scripts/verify_recovery.ps1). Valós futási bizonyítékok: [docs/evidence/recovery_drill_evidence.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/recovery_drill_evidence.txt) és [docs/evidence/pg_backup_snapshot.sql](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/pg_backup_snapshot.sql). |
| **10. Az AI-támogatott munkafolyamat szakmai ellenőrzése** | **4p** | [docs/AI_USAGE.md](file:///d:/DevOps/projekt-dobrotomi/docs/AI_USAGE.md) – Részletes elemzés az AI használatáról, az azonosított és javított 5 konkrét mérnöki/biztonsági hibáról, valamint a 4 automatizált validációs kapuról. |
| **Összesen** | **60p** | **Minden követelmény kóddal, konfigurációval, dokumentációval és futási bizonyítékkal lefedve.** |

---

## 3. Gyorsindítás és Reprodukció (Quick Start)

### Előfeltételek
- **Docker** és **Docker Compose** (konténerizált futtatáshoz)
- **Python 3.11 / 3.12** (opcionális, ha a teszteket közvetlenül host gépen is futtatni kívánjuk)

### A) Teljes Stack Indítása 1 Paranccsal (Windows PowerShell)
```powershell
.\scripts\bootstrap.ps1
```
*(Linux / macOS / WSL környezetben: `bash ./scripts/bootstrap.sh` vagy `docker compose up -d --build && curl -X POST http://localhost:8000/api/v1/admin/seed`)*

Indítás után az alábbi végpontok érhetők el:
- **FinOps & Chaos Vezérlőpult UI:** http://localhost:8000
- **Interaktív OpenAPI / Swagger UI:** http://localhost:8000/docs
- **Prometheus `/metrics` végpont:** http://localhost:8000/metrics
- **Prometheus Web UI & Alert Rules:** http://localhost:9090/alerts
- **Grafana SLI/SLO Dashboard:** http://localhost:3000 *(belépés: `admin` / `fxguard_admin`, vagy automatikus Viewer mód)*

---

## 4. Automatizált Tesztek és Helyreállítási Próba Futtatása

### 1. Unit, Integrációs Tesztek és Kódlefedettség (>90%)
```powershell
pip install -e ".[dev]"
pytest --cov=app --cov-report=term-missing
```

### 2. Linter és SAST Biztonsági Vizsgálat
```powershell
ruff check app tests
bandit -c pyproject.toml -r app
```

### 3. Chaos Engineering, DLQ Replay és PostgreSQL Backup/Restore Próba
A futó Docker Compose környezet ellen:
```powershell
.\scripts\verify_recovery.ps1
```
A szkript szimulálja a külső EKB API és a riasztási webhook kiesését, ellenőrzi a Circuit Breaker `OPEN` állapotát és az LKG fallbackkel történő költségrögzítést, végrehajtja a Redis DLQ újrajátszását (`REPLAYED`), majd elvégez egy teljes PostgreSQL `pg_dump` mentést, táblatörlést és sikeres visszaállítást.

---

## 5. Kubernetes, Terraform (IaC), Helm és ArgoCD (GitOps) Telepítés

Amennyiben lokális Kubernetes klaszteren (Kind / k3d / Minikube / Docker Desktop K8s) szeretnéd reprodukálni a deklaratív telepítést:

```bash
# 1. IaC: Izolált dev és prod namespace-ek, ResourceQuota-k és NetworkPolicy-k létrehozása Terraformmal
cd infra/terraform
terraform init
terraform apply -auto-approve

# 2. Deklaratív Helm telepítés Dev és Prod környezetbe
cd ../..
helm upgrade --install fxguard-dev deploy/helm/fxguard \
  -n fxguard-dev -f deploy/helm/fxguard/values.yaml -f deploy/helm/fxguard/values-dev.yaml

helm upgrade --install fxguard-prod deploy/helm/fxguard \
  -n fxguard-prod -f deploy/helm/fxguard/values.yaml -f deploy/helm/fxguard/values-prod.yaml

# 3. GitOps: ArgoCD Project és Application erőforrások alkalmazása
kubectl apply -f deploy/argocd/project.yaml
kubectl apply -f deploy/argocd/app-dev.yaml
kubectl apply -f deploy/argocd/app-prod.yaml
```
