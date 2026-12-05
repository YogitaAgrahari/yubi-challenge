FROM python:3.12.8-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# End-to-end: demo (known answers, batch pricing, curve, elasticity, benchmarks), then the full test suite.
CMD ["sh", "-c", "python -m bondengine demo --out out && python -m pytest"]
