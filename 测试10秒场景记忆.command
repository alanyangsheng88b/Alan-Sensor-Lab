#!/bin/zsh
cd "$(dirname "$0")" || exit 1
.venv/bin/python scene_memory/run_on_rdk.py --seconds 16 --output logs/runtime/scene-memory-latest.json
printf '\n测试结束，画面内存已释放。按回车关闭。'
read
