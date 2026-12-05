IMAGE ?= yubi-bond-engine

.PHONY: run test local ui clean

# One command, end to end (build image, run demo on sample data, run the test suite).
run:
	docker build -t $(IMAGE) .
	docker run --rm -v "$(CURDIR)/out:/app/out" $(IMAGE)

test:
	docker build -t $(IMAGE) .
	docker run --rm $(IMAGE) python -m pytest

# Same thing without Docker (needs Python 3.12+).
local:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.txt
	PYTHONPATH=src .venv/bin/python -m bondengine demo --out out
	PYTHONPATH=src .venv/bin/python -m pytest

ui:
	docker build -t $(IMAGE) .
	docker run --rm -p 8000:8000 $(IMAGE) python -m bondengine serve --host 0.0.0.0 --port 8000

clean:
	rm -rf out .venv .pytest_cache .hypothesis
