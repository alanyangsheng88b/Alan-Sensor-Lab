#!/usr/bin/env python3
"""Read-only cloud-tool status; this is not a live microphone/ASR status probe."""
import sys,subprocess,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from runtime import CFG,ensure_ssh,ssh_options,target
if not CFG.get('voice_enabled'):raise SystemExit('语音开机服务尚未安装；临时测试状态见验收记录。')
ensure_ssh();r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),'systemctl is-active digua-yolo-voice.service; cat /run/digua-voice/state.json'],capture_output=True,text=True,timeout=10);print('以下为MCP连接及最近一次调用记录；最近结果不是当前实时人数。');print(r.stdout)
