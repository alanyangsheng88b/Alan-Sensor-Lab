#!/bin/zsh
cd "${0:A:h}"
exec .venv/bin/python -m pose.manage stop --apply
