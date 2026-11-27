#!/bin/sh
# Pins every dependency (and its dependencies) to exact versions with hashes, then audits them for known CVEs.
set -e
pip install --upgrade pip pip-tools pip-audit
pip-compile --generate-hashes --output-file requirements.txt requirements.in
pip-audit -r requirements.txt
