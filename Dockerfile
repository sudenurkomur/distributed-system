FROM python:3.12-slim AS base
WORKDIR /lab
COPY requirements-runtime.txt .
RUN pip install --no-cache-dir -r requirements-runtime.txt
COPY apps apps
COPY packages packages
ENTRYPOINT ["python", "-m"]

FROM base AS training
COPY requirements-training.txt .
RUN pip install --no-cache-dir -r requirements-training.txt

FROM base AS runtime
USER 65534:65534
