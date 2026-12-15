FROM node:22-alpine AS frontend
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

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

FROM base AS dashboard-api

COPY requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt
COPY --from=frontend /web/dist /lab/frontend/dist
USER 65534:65534

FROM base AS station-stream
COPY requirements-streaming.txt .
RUN pip install --no-cache-dir -r requirements-streaming.txt
USER 65534:65534

FROM base AS runtime
USER 65534:65534
