VENV_BIN ?= ./.venv/bin
PYLINTHOME ?= .pylint.d

export PYLINTHOME

UV := $(shell command -v uv 2>/dev/null)

ifdef UV
BLACK := uv run black
RUFF := uv run ruff
FLAKE8 := uv run flake8
PYLINT := uv run pylint
PYTEST := uv run pytest
UVICORN := uv run uvicorn
else ifneq (,$(wildcard $(VENV_BIN)/pytest))
BLACK := $(VENV_BIN)/black
RUFF := $(VENV_BIN)/ruff
FLAKE8 := $(VENV_BIN)/flake8
PYLINT := $(VENV_BIN)/pylint
PYTEST := $(VENV_BIN)/pytest
UVICORN := $(VENV_BIN)/uvicorn
else
BLACK := black
RUFF := ruff
FLAKE8 := flake8
PYLINT := pylint
PYTEST := python3 -m pytest
UVICORN := python3 -m uvicorn
endif

sync:
	uv sync

format: black ruff
lint: flake8 pylint

black:
	$(BLACK) ./src
	$(BLACK) ./tests

flake8:
	$(FLAKE8) --ignore E501,E402,F401,W503,C0414 ./src
	$(FLAKE8) --ignore E501,E402,F401,W503,C0414 ./tests

pylint:
	@mkdir -p $(PYLINTHOME)
	$(PYLINT) ./src ./tests

ruff:
	$(RUFF) check --fix ./src
	$(RUFF) check --fix ./tests

test:
	$(PYTEST) .

dev:
	$(UVICORN) src:app --reload --port 3000 --loop uvloop

clean:
	docker stop infinity-api || true
	docker rm infinity-api || true
	docker system prune -fa

build:
	docker build -t infinity-api . --no-cache

buildx:
	docker buildx build --platform linux/amd64 -t infinity-api . --no-cache

.PHONY: sync black flake8 pylint test dev clean build buildx ruff format lint
