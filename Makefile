UV := PATH=$(HOME)/.local/bin:$$PATH uv
PYTHONPATH := $(CURDIR)/ros2_ws/src/pi_voice_terminal

.PHONY: sync lint test check

sync:
	$(UV) sync --dev

lint:
	PYTHONPATH=$(PYTHONPATH) ./.venv/bin/ruff check tests ros2_ws/src/pi_voice_terminal/pi_voice_terminal

test:
	PYTHONPATH=$(PYTHONPATH) ./.venv/bin/pytest

check: lint test
