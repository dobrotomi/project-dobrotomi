# ADR-002: IaC (Terraform), Deklaratív Csomagolás (Helm) és GitOps (ArgoCD) Szétválasztása

- **Státusz:** Elfogadva
- **Dátum:** 2026-11-20

## Kontextus
A rendszernek támogatnia kell az elkülönített környezeteket (`dev` és `prod`), a deklaratív telepítést, a verzióváltást, a visszaállítást (rollback), az Infrastructure as Code (IaC) reprodukálhatóságot és a GitOps alapú kiadáskezelést fizetős felhő-előfizetés kényszere nélkül.

## Döntés
1. **IaC réteg ([infra/terraform/](file:///d:/DevOps/projekt-dobrotomi/infra/terraform/main.tf)):** A Terraform (és OpenTofu) felel a klaszter-szintű alapinfrastruktúráért: az izolált `fxguard-dev` és `fxguard-prod` namespace-ekért, a környezetenként eltérő `ResourceQuota` erőforrás-korlátokért és a `NetworkPolicy` szabályokért.
2. **Alkalmazás-csomagolás ([deploy/helm/fxguard/](file:///d:/DevOps/projekt-dobrotomi/deploy/helm/fxguard/Chart.yaml)):** Saját Helm chart tartalmazza a Kubernetes manifest sablonokat (`Deployment`, `StatefulSet`, `Service`, `Ingress`, `ConfigMap`, `Secret`, `PodDisruptionBudget`, `HorizontalPodAutoscaler`). A környezeti eltéréseket a [values-dev.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/helm/fxguard/values-dev.yaml) (1 replika, `DEBUG` log) és a [values-prod.yaml](file:///d:/DevOps/projekt-dobrotomi/deploy/helm/fxguard/values-prod.yaml) (3 replika, HPA, PDB `minAvailable: 2`, `INFO` log) vezérli.
3. **GitOps CD ([deploy/argocd/](file:///d:/DevOps/projekt-dobrotomi/deploy/argocd/app-prod.yaml)):** Az ArgoCD `Application` erőforrások figyelik a Git repositoryt (`automated: { prune: true, selfHeal: true }`). A GitHub Actions CD pipeline ([cd-release.yml](file:///d:/DevOps/projekt-dobrotomi/.github/workflows/cd-release.yml)) új image építése után commitolja az új image taget a `values-*.yaml` fájlba.

## Következmények
- **Előny:** Tiszta felelősségi körök (Terraform = platform és kvóták, Helm = alkalmazás sablonok, ArgoCD = folyamatos állapot-szinkronizáció). A verzióváltás és a rollback egyaránt végrehajtható `git revert` (GitOps) vagy `helm rollback` paranccsal.
