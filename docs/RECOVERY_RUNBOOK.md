# Megbízhatósági és Helyreállítási Kézikönyv (Disaster Recovery & Self-Healing Runbook)

Ez a dokumentum az **FxGuard** rendszer kipróbált és automatizált helyreállítási eljárásait tartalmazza három szinten:
1. **Alkalmazás- és Integrációs szint:** Külső szolgáltató kiesése, Circuit Breaker LKG Fallback és Redis Dead-Letter Queue (DLQ) újrajátszás.
2. **Adatbázis szint:** PostgreSQL adatmentés (`pg_dump`), adatvesztés szimulációja és pont-időbeli visszaállítás (`psql` / `pg_restore`).
3. **Telepítési / Kubernetes és GitOps szint:** Hibás kiadás visszaállítása (`helm rollback` és ArgoCD GitOps `git revert`).

> [!TIP]
> A teljes helyreállítási gyakorlat **egyetlen paranccsal, automatizáltan lefuttatható és reprodukálható** a [scripts/verify_recovery.ps1](file:///d:/DevOps/projekt-dobrotomi/scripts/verify_recovery.ps1) szkripttel, amely a futási bizonyítékokat a [docs/evidence/recovery_drill_evidence.txt](file:///d:/DevOps/projekt-dobrotomi/docs/evidence/recovery_drill_evidence.txt) fájlba rögzíti.

---

## 1. Eljárás: Külső API / Webhook Kiesés Kezelése és Redis DLQ Replay

### Tünetek (Detektálás)
- A Prometheus `FxGuardCircuitBreakerOpen` (`fxguard_circuit_breaker_state == 1`) vagy `FxGuardDeadLetterQueueBacklog` (`fxguard_dlq_depth > 0`) riasztást küld.
- A `/health/ready` végpont válaszában `"circuit_breaker": "OPEN"` és `"dlq_depth": N` ($N > 0$) látható.

### Automatikus Védelem (Mit csinál a rendszer beavatkozás nélkül?)
- Az `fx-api` a Circuit Breaker nyitásakor azonnal átvált a Redis `fxguard:rates:lkg:EUR` (vagy PostgreSQL) **Last-Known-Good (LKG)** árfolyamokra. A többvalutás költségrögzítés (`POST /api/v1/expenses`) **megszakítás nélkül működik**, a rekordok `rate_was_stale: true` jelölést kapnak.
- A sikertelen riasztási webhookok a Redis `fxguard:alerts:dlq` listába kerülnek, az adatbázisban pedig `FAILED_DLQ` státuszt kapnak.

### Helyreállítási Lépések (Recovery Execution)
1. **Hiba okának megszüntetése / Chaos mód kikapcsolása:**
   ```bash
   curl -X POST http://localhost:8000/api/v1/admin/chaos \
     -H "Content-Type: application/json" \
     -d '{"simulate_fx_outage": false, "simulate_webhook_outage": false}'
   ```
2. **DLQ ellenőrzése:**
   ```bash
   curl http://localhost:8000/api/v1/admin/dlq
   ```
3. **DLQ újrajátszása (Replay):**
   ```bash
   curl -X POST http://localhost:8000/api/v1/admin/dlq/replay
   ```
4. **Ellenőrzés:** A `/health/ready` végponton `circuit_breaker == "CLOSED"` és `dlq_depth == 0`, az `/api/v1/alerts/events` listában pedig az érintett események státusza `REPLAYED`.

---

## 2. Eljárás: PostgreSQL Adatbázis Mentés és Visszaállítás (Backup & Restore)

### 1. Konzisztens logikai mentés készítése (`pg_dump`)
```bash
docker exec fxguard-postgres pg_dump -U fxguard -d fxguard --clean --if-exists > docs/evidence/pg_backup_snapshot.sql
```

### 2. Adatvesztés / Korrupció helyreállítása mentésből
Ha egy hibás migráció vagy operátori hiba miatt sérülnek az adatok (pl. `DELETE FROM expenses;`):
```bash
cat docs/evidence/pg_backup_snapshot.sql | docker exec -i fxguard-postgres psql -U fxguard -d fxguard
```

### 3. Visszaállítás ellenőrzése
```bash
curl -fsS http://localhost:8000/api/v1/expenses | jq 'length'
```

---

## 3. Eljárás: Kubernetes / Helm Verzióváltás és Visszaállítás (Rollback)

### A) Deklaratív Helm Upgrade és Rollback
Ha egy új verzió (`1.2.0-broken`) telepítése során a Readiness Probe nem áll fel vagy megnő az 5xx hibaarány:

```bash
# 1. Verzióváltás (Upgrade)
helm upgrade --install fxguard deploy/helm/fxguard \
  -n fxguard-prod --create-namespace \
  -f deploy/helm/fxguard/values.yaml \
  -f deploy/helm/fxguard/values-prod.yaml \
  --set image.tag="1.2.0" --atomic --timeout 120s

# 2. Kiadási történet lekérdezése
helm history fxguard -n fxguard-prod

# 3. Azonnali visszaállítás az előző stabil (Revision 1) kiadásra
helm rollback fxguard 1 -n fxguard-prod --wait
```

### B) GitOps (ArgoCD) Visszaállítás
Mivel az ArgoCD (`deploy/argocd/app-prod.yaml`) `selfHeal: true` és `prune: true` beállítással figyeli a Git repositoryt, a kanonikus visszaállítás a Gitben tárolt kívánt állapot (`values-prod.yaml`) visszaforgatásával történik:

```bash
git revert HEAD --no-edit
git push origin main
# Az ArgoCD automatikusan érzékeli a változást és visszaállítja a korábbi konténer image taget.
```
