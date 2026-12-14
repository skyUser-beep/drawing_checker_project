#!/usr/bin/env bash
set -e
python3 -m venv venv && source venv/bin/activate
pip install --upgrade pip && pip install -r requirements-full.txt
python -m drawing_checker make-sample
echo "Done. Run: python -m drawing_checker gui   |   python -m drawing_checker web"
