#!/bin/zsh
cd "${0:A:h}"
exec .venv/bin/python tools/network_setup.py
