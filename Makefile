PYTHON ?= .venv/bin/python
export PYTHONPATH := $(CURDIR)/src:$(CURDIR)
.PHONY: setup test lint console-build console-test console-dev demo simulate replay view console sim-smoke train train-smoke export sim-accept ankle fit-review mount servo-check hat-step cad dynamics sweep

setup:
	uv sync --frozen --native-tls
	$(PYTHON) -m mb.assets
	$(PYTHON) -c 'import sys,mujoco,numpy,onnxruntime; print(sys.version, "MuJoCo",mujoco.__version__, "NumPy",numpy.__version__,"ORT",onnxruntime.__version__)'
	@printf '%s\n' '#!/bin/sh' 'exec "$(CURDIR)/mb" "$$@"' > .venv/bin/mb
	@chmod +x .venv/bin/mb

test:
	$(PYTHON) -m pytest -q

lint:
	.venv/bin/ruff check src tests training hardware web/e2e/serve.py
	.venv/bin/ruff format --check src tests training hardware web/e2e/serve.py

web/node_modules/.package-lock.json: web/package.json web/package-lock.json
	npm ci --prefix web --ignore-scripts --no-audit --no-fund

console-build: web/node_modules/.package-lock.json
	npm run build --prefix web

web/dist/index.html: $(shell find web/src web/public -type f) web/vite.config.js web/index.html web/tsconfig.json web/package.json web/package-lock.json
	$(MAKE) console-build

console: web/dist/index.html
	./mb console $(ARGS)

console-dev: web/node_modules/.package-lock.json
	npm run dev --prefix web

console-test: console-build
	npm test --prefix web

demo simulate replay view sim-smoke:
	./mb $@ $(ARGS)

train train-smoke export sim-accept:
	$(PYTHON) -m training $@ $(ARGS)

ankle:
	uv run --script hardware/ankle.py $(ARGS)

fit-review:
	$(PYTHON) -m hardware.fit_review $(ARGS)

mount:
	$(PYTHON) -m hardware.mount $(ARGS)

servo-check:
	uv run --script hardware/servo_review.py $(ARGS)

hat-step:
	uv run --script hardware/mount_c1_step.py $(ARGS)

cad:
	uv run --script hardware/cad/build.py $(ARGS)

dynamics sweep:
	uv run --script hardware/cad/$@.py $(ARGS)
