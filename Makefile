# PRISM — установка и разработка. `make` без аргументов — список целей.
#
# ДВА ИНСТРУМЕНТА, НЕ ПУТАТЬ:
#   • make  — ПОСТАВИТЬ и РАЗРАБАТЫВАТЬ (окружение, инструменты осей, тесты, линт).
#   • prism — ПОЛЬЗОВАТЬСЯ бенчмарком (prism leaderboard / score / check / generate).
#             У prism свой --help и флаги; make флаги НЕ принимает. `prism` без аргументов
#             печатает шпаргалку. Совет: `source .venv/bin/activate` → зовите prism напрямую.
#
# Окружение управляет uv (https://docs.astral.sh/uv/): `uv sync` собирает .venv из
# pyproject.toml, `uv run <cmd>` запускает в нём. Нет uv? → curl -LsSf https://astral.sh/uv/install.sh | sh
#
# Готовые рецепты установки (по умолчанию код исполняется в Docker — песочница):
#   make setup-all     — ВСЁ в Docker: окружение + образы инструментов (A) + учебная 1С (B)
#   make setup-docker  — окружение + docker-образы инструментов A (без учебной 1С B)
#   make setup         — хостовый dev-режим: инструменты осей на ХОСТ (зови с --runner/--bsl local)

UV    ?= uv
VENV  ?= .venv
# Адрес dev-сервера документации (make docs-serve). Порт 8000 часто занят другим
# приложением — переопредели: make docs-serve DOCS_ADDR=127.0.0.1:8001
DOCS_ADDR ?= 127.0.0.1:8000

ONESCRIPT_IMAGE := prism-onescript:2.0.1
BSL_LS_IMAGE    := prism-bsl-ls:0.29.0

# MODE=docker — тумблер песочниц для `make test` (интеграция в контейнерах вместо хоста).
# Для самих прогонов prism песочница выбирается флагом: prism ... --runner/--bsl docker.
ifdef MODE
export PRISM_RUNNER := $(MODE)
export PRISM_BSL    := $(MODE)
endif

.DEFAULT_GOAL := help
.PHONY: help setup setup-all setup-docker venv tools images image-onescript image-bsl-ls image-onec images-list onec-guide test test-fast lint docs docs-serve docs-build clean

help:  ## показать этот список
	@echo "Пользоваться бенчмарком — командой prism (свой --help и флаги):"
	@echo "    prism                       шпаргалка: что делать"
	@echo "    prism leaderboard           посмотреть результаты (мгновенно)"
	@echo "    prism score | check | generate    оценить / проверить / сгенерировать"
	@echo "    prism <команда> --help      все флаги команды"
	@echo ""
	@echo "make — установка и разработка (флаги make НЕ принимает; параметр как VAR=значение):"
	@awk 'BEGIN{FS=":.*?## "} \
		/^##@/{printf "\n  \033[1m%s\033[0m\n", substr($$0,5); next} \
		/^[a-zA-Z_-]+:.*?## /{printf "    \033[36m%-16s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

##@ Установка
setup-all: venv images  ## ВСЁ в Docker (дефолт): окружение + образы инструментов A + учебная 1С B
	@"$(VENV)/bin/python" -m harness.execute.onec.image --optional
setup-docker: venv images  ## окружение (uv) + docker-образы инструментов A (без учебной 1С B)
setup: venv tools  ## хостовый dev-режим: инструменты осей на ХОСТ (зови с --runner/--bsl local)

##@ Инструменты осей
tools:  ## OneScript + BSL LS на ХОСТ (bootstrap-скрипты)
	./tools/get-onescript.sh
	./tools/get-bsl-ls.sh
images: image-onescript image-bsl-ls  ## собрать оба docker-образа инструментов
image-onescript:  ## образ песочницы M (OneScript)
	docker build -t $(ONESCRIPT_IMAGE) -f docker/onescript.Dockerfile .
image-bsl-ls:  ## образ инструмента S/O (BSL LS на JRE 21)
	docker build -t $(BSL_LS_IMAGE) -f docker/bsl-ls.Dockerfile .
image-onec: venv  ## образ 1С по RELEASE или VERSION, путь к установщику в DIST
	@"$(VENV)/bin/python" -m harness.execute.onec.image
images-list:  ## локальные образы PRISM, их теги и ID
	@docker image ls --filter 'reference=prism-*:*' --format 'table {{.Repository}}\t{{.Tag}}\t{{.ID}}\t{{.Size}}'
onec-guide:  ## как собрать образ учебной 1С для своего выпуска
	@echo 'Скачайте учебную 1С для Linux x64 с https://developer.1c.ru'
	@echo 'Положите один .run или .tar.gz в tools/1ce-training/<полная версия>/ либо задайте DIST.'
	@echo 'make image-onec RELEASE=prism-1.0-0626'
	@echo 'make image-onec VERSION=8.3.27.1508 DIST=/путь/к/архиву.tar.gz'
	@echo 'Без параметров используется выпуск по умолчанию. Существующий тег не перезаписывается.'
	@echo 'Дистрибутив и образ остаются локальными. Проверка образов — make images-list.'

##@ Разработка
venv: $(VENV)  ## python-окружение (.venv) — uv sync
$(VENV): pyproject.toml uv.lock .python-version
	$(UV) sync
	@touch $(VENV)
test: venv  ## все тесты параллельно -n auto (интеграция с реальной 1С/OneScript — минуты; MODE=docker)
	$(UV) run pytest -q -n auto
test-fast: venv  ## экспресс: только быстрые тесты, без реальной песочницы (секунды)
	$(UV) run pytest -q -m "not slow"
lint: venv  ## ruff (check + format) + pre-commit (как в CI)
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run pre-commit run --all-files
docs: venv  ## регенерировать таблицы лидерборда и бейджи в README/status (алиас prism docs)
	$(UV) run prism docs
docs-serve: venv  ## локальный предпросмотр документации (MkDocs); порт сменить: DOCS_ADDR=127.0.0.1:8001
	$(UV) sync --group docs
	$(UV) run mkdocs serve -a $(DOCS_ADDR)
docs-build: venv  ## собрать статический сайт документации в site/ (MkDocs)
	$(UV) sync --group docs
	$(UV) run mkdocs build
clean:  ## убрать venv, рабочие и build-артефакты (данные results/ не трогает)
	rm -rf $(VENV) site build *.egg-info .pytest_cache .ruff_cache work
