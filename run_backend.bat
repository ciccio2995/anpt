@echo off
python -m venv .venv
call .venv\Scripts\activate
python -m pip install -U pip
pip install -r requirements.txt
if not exist .env copy .env.example .env
python web_interface.py
