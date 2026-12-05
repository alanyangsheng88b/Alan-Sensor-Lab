#!/bin/zsh
cd "${0:A:h}"
exec .venv/bin/python voice/configure_endpoint.py
