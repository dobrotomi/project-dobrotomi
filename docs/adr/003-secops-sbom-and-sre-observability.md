# ADR-003: DevSecOps (Trivy, Bandit, Syft SBOM, Titokkezelés) és SRE Megfigyelhetőség

- **Státusz:** Elfogadva
- **Dátum:** 2026-11-20

## Kontextus
A pontozási mátrix 7 pontot rendel az artifact-, SBOM-, biztonsági vizsgálat- és titokkezeléshez, valamint 7 pontot a metrikák, naplózás, dashboard és SLI/SLO területhez.

## Döntés
1. **Konténer Hardening:** Multi-stage [Dockerfile](file:///d:/DevOps/projekt-dobrotomi/Dockerfile) `python:3.12-slim-bookworm` alapon, dedikált `10001` non-root felhasználóval (`runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `capabilities: drop: [ALL]`).
2. **Automatikus Biztonsági Kapuk és SBOM a CI-ban:**
   - **SAST:** `bandit` a Python forráskódra.
   - **SCA:** `pip-audit` a Python csomagfüggőségekre.
   - **Konténer Scan:** `Trivy` (`CRITICAL,HIGH` CVE-k szűrése).
   - **SBOM:** `Anchore Syft` által generált `CycloneDX JSON` (`fxguard-sbom.cyclonedx.json`), amely CI artifactként és release mellékletként is letölthető.
3. **Titokkezelés:** A Git repositoryban soha nem tárolunk éles titkot (`.env` kizárva `.gitignore`-ral, csak `.env.example` sablon van). Kubernetes környezetben a Helm chart támogatja a külsőleg (pl. **Bitnami SealedSecrets** vagy **External Secrets Operator** által) létrehozott Secret csatolását a `secrets.existingSecretName` paraméterrel (`secrets.create=false`).
4. **Megfigyelhetőség (Prometheus + Grafana + Struktúrált JSON Log):**
   - Minden HTTP kérés egyedi `X-Request-ID` korrelációs azonosítót kap, amely bekerül a JSON logokba (`JsonFormatter`) és a válasz fejlécébe.
   - A `/metrics` végpont mind a technikai RED metrikákat, mind az üzleti és reziliencia metrikákat (`fxguard_circuit_breaker_state`, `fxguard_dlq_depth`, `fxguard_budget_utilization_ratio`) publikálja.
