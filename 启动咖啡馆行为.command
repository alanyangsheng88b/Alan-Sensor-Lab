#!/bin/zsh
cd -- "$(dirname -- "$0")" || exit 1
exec .venv/bin/python scene_memory/cafe/deploy.py start
