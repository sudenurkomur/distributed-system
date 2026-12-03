#!/bin/sh
set -eu
docker compose --profile dashboard --profile observability config --format json |
    python3 scripts/security/check-exposure.py
