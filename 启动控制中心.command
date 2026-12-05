#!/bin/zsh
cd -- "${0:A:h}" || exit 1
if [[ ! -x .venv/bin/python ]]; then
 echo '项目 Python 环境缺失：请恢复本目录 .venv 后重试。'
 read '?按回车关闭。'
 exit 1
fi
exec .venv/bin/python control_center/launcher.py
