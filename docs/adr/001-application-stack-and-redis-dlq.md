# ADR-001: Moduláris Python/FastAPI Architektúra és Redis Dual-Purpose (Cache + DLQ)

- **Státusz:** Elfogadva
- **Dátum:** 2026-11-20

## Kontextus
A projekt követelménye egy **egy fő által megvalósítható és üzemeltethető, de nem triviális** rendszer kialakítása, amely rendelkezik felhasználói/API belépési ponttal, tartós adattárolással, külső integrációval és érdemi háttérfeldolgozással.

## Döntés
1. **Keretrendszer:** Python 3.12 + **FastAPI** + **SQLAlchemy 2.0**. Ugyanaz a kódbázis és Docker image szolgálja ki az API-t (`uvicorn app.main:app`) és a háttér-workert (`python -m app.worker`), így nincs kódduplikáció és egyetlen konténer artifactot kell verziózni, SBOM-ozni és biztonsági vizsgálatnak alávetni.
2. **Adattárolás:** **PostgreSQL 16** a relációs tranzakciós és historikus árfolyam/audit adatokhoz.
3. **Gyorsítótár és Üzenetsor (Alternatíva indoklása):** Külön nehézsúlyú üzenetbróker (pl. Kafka vagy RabbitMQ) helyett **Redis 7**-et használunk kettős szerepben:
   - *Árfolyam Cache és Last-Known-Good (LKG) tároló* a Circuit Breaker fallbackhez.
   - *Dead-Letter Queue (`fxguard:alerts:dlq`)* a sikertelen riasztások atomi (`RPUSH` / `LPOP`) tárolásához és újrajátszásához.

## Következmények
- **Előny:** Alacsony memória- és erőforrás-igény (lokális Docker Compose és lokális Kubernetes klaszteren is gyorsan elindul), miközben teljes értékűen demonstrálja a gyorsítótárazást és az aszinkron DLQ hiba-helyreállítást.
- **Hátrány / Kompromisszum:** A Redis lista alapú DLQ nem nyújt komplex topic-routingot, de az FxGuard egyfős méretezéséhez és az SLO/DLQ követelményekhez pontosan illeszkedik.
