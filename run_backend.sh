#!/usr/bin/env bash
python -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -r requirements.txt
cp -n .env.example .env 2>/dev/null || true
python web_interface.py
