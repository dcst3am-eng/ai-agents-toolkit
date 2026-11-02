FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

COPY components/uer/requirements.txt /opt/uer-requirements.txt
RUN python -m pip install --no-cache-dir -r /opt/uer-requirements.txt

COPY components/redmine-task-management/requirements-dev.txt /opt/redmine-requirements.txt
RUN python -m pip install --no-cache-dir -r /opt/redmine-requirements.txt

ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /workspace
USER 65532:65532

CMD ["python", "scripts/check.py"]
