FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-resolver.txt /opt/requirements-resolver.txt
RUN python -m pip install --no-cache-dir -r /opt/requirements-resolver.txt

ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /workspace
USER 65532:65532

CMD ["python", "-m", "unittest", "discover", "-s", "tests", "-v"]
