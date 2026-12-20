ifeq ($(OS),Windows_NT)
	PYTHON_SYS := py -3.14
	VENV_REL := backend\.venv\Scripts
	PY_ROOT := $(VENV_REL)\python.exe
	PIP_ROOT := $(VENV_REL)\pip.exe
	PY_SUB := ..\$(VENV_REL)\python.exe
	MKDIR_REPORTS := if not exist reports mkdir reports
else
	PYTHON_SYS := python3
	VENV_REL := backend/.venv/bin
	PY_ROOT := $(VENV_REL)/python
	PIP_ROOT := $(VENV_REL)/pip
	PY_SUB := ../$(VENV_REL)/python
	MKDIR_REPORTS := mkdir -p reports
endif

.PHONY: setup db-up migrate api worker web lint test test-backend test-frontend eval dataset report

setup:
	$(PYTHON_SYS) -m venv backend/.venv
	$(PY_ROOT) -m pip install --upgrade pip
	$(PIP_ROOT) install -e "backend[dev]"
	cd frontend && npm install

db-up:
	@echo "Ensure PostgreSQL is running, then run:"
	@echo "  createdb -U postgres invoice_intel"
	@echo "  createdb -U postgres invoice_intel_test"

migrate:
	cd backend && $(PY_SUB) -m alembic upgrade head

api:
	cd backend && $(PY_SUB) -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

worker:
	cd backend && $(PY_SUB) -m celery -A app.workers.celery_app worker --loglevel=info --pool=solo

web:
	cd frontend && npm run dev

lint:
	cd backend && $(PY_SUB) -m ruff check app tests
	cd backend && $(PY_SUB) -m black --check app tests
	cd backend && $(PY_SUB) -m mypy app
	cd frontend && npm run lint

test-backend:
	$(MKDIR_REPORTS)
	cd backend && $(PY_SUB) -m pytest --junitxml=../reports/junit-backend.xml --cov=app --cov-report=xml:../reports/coverage-backend.xml --cov-report=term > ../reports/coverage-backend-summary.txt

test-frontend:
	$(MKDIR_REPORTS)
	cd frontend && npm run test:junit

test: test-backend test-frontend report

report:
	$(PY_ROOT) scripts/make_test_report.py

dataset:
	$(PY_ROOT) eval/generate_dataset.py

eval:
	$(PY_ROOT) eval/run_eval.py
