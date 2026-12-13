PYTHON ?= python3
export PYTHONDONTWRITEBYTECODE := 1
export PYTHONNOUSERSITE := 1

.PHONY: all native studio test audit regression app mcp-check

all: native desktop/build/Venus

native:
	$(PYTHON) -B native/build_native.py

desktop/build/Venus: desktop/Launcher.swift
	mkdir -p desktop/build
	xcrun swiftc -O $< -o $@

studio: all
	./venus studio

audit:
	$(PYTHON) -B tools/check_public.py

test: audit
	$(PYTHON) -B tests/public.py

mcp-check:
	$(PYTHON) -B tools/mcp_config.py --check
	$(PYTHON) -B tools/mcp_config.py --lang zh-Hans --check

regression: all test
	$(PYTHON) -B tools/verify_release.py "build/check-$(shell date +%Y%m%d-%H%M%S)"

app: all test
	$(PYTHON) -B tools/build_studio.py --output "build/Venus Engine.app" $(if $(PYTHON_HOME),--python-home "$(PYTHON_HOME)")
