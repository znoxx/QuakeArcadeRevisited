#!/bin/bash
python3 -m venv .venv
source .venv/bin/activate
.venv/bin/pip install -r requirements.txt
chmod +x *.py
chmod +x *.sh

