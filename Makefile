.PHONY: up down logs test lint security helm-lint verify-recovery clean

up:
	docker compose up -d --build
	@echo "Waiting for /health/ready..."
	@sleep 5
	curl -fsS -X POST http://localhost:8000/api/v1/admin/seed || true

down:
	docker compose down -v

logs:
	docker compose logs -f fx-api fx-worker

test:
	pytest --cov=app --cov-report=term-missing

lint:
	ruff check app tests

security:
	bandit -c pyproject.toml -r app
	pip-audit

helm-lint:
	helm lint deploy/helm/fxguard -f deploy/helm/fxguard/values.yaml -f deploy/helm/fxguard/values-dev.yaml
	helm lint deploy/helm/fxguard -f deploy/helm/fxguard/values.yaml -f deploy/helm/fxguard/values-prod.yaml

verify-recovery:
	bash ./scripts/verify_recovery.sh

clean:
	rm -rf .pytest_cache .ruff_cache .coverage coverage.xml junit-report.xml *.egg-info fxguard_local.db
