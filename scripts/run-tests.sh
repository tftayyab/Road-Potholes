#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../backend"
python -m pip install -r requirements.txt pytest httpx
PYTHONPATH=. python -m pytest -q tests
