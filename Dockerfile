FROM python:3.12-slim
WORKDIR /lab
COPY requirements-runtime.txt .
RUN pip install --no-cache-dir -r requirements-runtime.txt
COPY apps apps
COPY packages packages
USER 65534:65534
ENTRYPOINT ["python", "-m"]
