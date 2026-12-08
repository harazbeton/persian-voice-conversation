#!/bin/bash
# Linux/macOS runner (for testing only; the target is Windows).
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
. .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
if [ ! -f .env ]; then
  cp .env.example .env
fi
echo "Running on http://127.0.0.1:5000"
python app.py
