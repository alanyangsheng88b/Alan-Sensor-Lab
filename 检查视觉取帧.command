#!/bin/zsh
cd "$(dirname "$0")" || exit 1
.venv/bin/python scripts/launch.py start --no-browser || exit 1
.venv/bin/python voice/check_vision.py --base-url http://127.0.0.1:8765
printf '\n按回车关闭。'
read
