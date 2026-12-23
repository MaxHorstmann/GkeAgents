# Minimal analysis sandbox: Python + DuckDB, non-root, no secrets baked in.
FROM python:3.12-slim

RUN pip install --no-cache-dir duckdb==1.4.1 pandas==2.3.3 pyarrow==21.0.0

RUN useradd --uid 1000 --create-home --home-dir /work sandbox
USER 1000
WORKDIR /work
CMD ["sleep", "infinity"]
