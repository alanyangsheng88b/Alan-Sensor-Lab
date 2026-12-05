#!/bin/zsh
cd -- "$(dirname -- "$0")" || exit 1
printf '输入问题（如：过去十分钟是否有人出现？）：\n'
IFS= read -r question
exec .venv/bin/python scene_memory/remote.py run -- ask "$question"
