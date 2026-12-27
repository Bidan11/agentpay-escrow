#!/usr/bin/env bash
# One command: set up a venv, install deps, run tests, run the live demo.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt pytest
echo "== unit tests =="
.venv/bin/python -m pytest tests/ -q
echo
echo "== live demo on Stellar testnet =="
.venv/bin/python -m agentpay.demo
