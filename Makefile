# SchoolSync. On a machine with only Python 3.11+ and PostgreSQL 16:
#   make setup migrate seed run    starts the service on http://localhost:8000
#   make test                      runs every test
# Settings come from the environment. A local .env file (copy .env.example) is loaded if present.

-include .env
export

# First Python on the PATH that is 3.11 or newer. Override with: make setup PYTHON=/path/to/python3
PYTHON ?= $(shell for p in python3.13 python3.12 python3.11 python3; do \
	command -v $$p >/dev/null 2>&1 && $$p -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null \
	&& { echo $$p; break; }; done)
VENV := .venv
BIN := $(VENV)/bin
HOST ?= 127.0.0.1
PORT ?= 8000
TEST_API_PORT ?= 8001

.PHONY: setup migrate seed run test test-own test-public

setup:    ## create a virtual environment and install dependencies
	@test -n "$(PYTHON)" || { echo "Python 3.11+ not found. Install it or pass PYTHON=/path/to/python3.11"; exit 1; }
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --quiet --upgrade pip
	$(BIN)/pip install --quiet -r requirements-dev.txt

migrate:  ## create every table the service needs (safe on an empty database, safe to re-run)
	$(BIN)/alembic upgrade head

seed:     ## load the raw rows
	$(BIN)/python seed/load_seed.py

run:      ## start the API on http://localhost:8000
	$(BIN)/uvicorn app.main:app --host $(HOST) --port $(PORT)

test: test-own test-public  ## run every test: ours, then the public ones

test-own:  ## run our unit and database tests (the database tests use TEST_DATABASE_URL)
	@test -n "$$TEST_DATABASE_URL" || { echo "Set TEST_DATABASE_URL to an empty database the tests may reset (see .env.example)."; exit 1; }
	$(BIN)/pytest tests --ignore=tests/public

# The public tests talk to a running service. This starts a fresh one on a spare port (against
# DATABASE_URL, as the tests expect), runs them, and stops it again even if they fail. It logs
# warnings and errors only, so its output doesn't bury the test results.
# Extra pytest arguments: make test-public ARGS="-k suggestions"
test-public:  ## run the public tests against a fresh server
	@LOG_LEVEL=WARNING $(BIN)/uvicorn app.main:app --host 127.0.0.1 --port $(TEST_API_PORT) --log-level warning & pid=$$!; \
	trap 'kill $$pid' EXIT; \
	$(BIN)/python scripts/wait_healthy.py http://127.0.0.1:$(TEST_API_PORT) && \
	BASE_URL=http://127.0.0.1:$(TEST_API_PORT) $(BIN)/pytest tests/public $(ARGS)
