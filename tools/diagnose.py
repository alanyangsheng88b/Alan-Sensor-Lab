#!/usr/bin/env python3
"""Read-only diagnostics. No credentials, network edits or uploads."""
import sys,subprocess,json,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from runtime import ROOT,CFG,ensure_ssh,ssh_options,target
from launch import status
report={'time':time.time(),'local':status()}
try:
 ensure_ssh()
 cmd="printf '==service==\\n'; systemctl is-enabled digua-yolo.service; systemctl is-active digua-yolo.service; printf '==camera==\\n'; ls -l /dev/video0; printf '==network==\\n'; nmcli -f DEVICE,TYPE,STATE,CONNECTION device; printf '==profiles==\\n'; nmcli -f NAME,TYPE,AUTOCONNECT connection; printf '==recent service log==\\n'; journalctl -u digua-yolo.service -n 35 --no-pager"
 r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),cmd],capture_output=True,text=True,timeout=20);report['rdk']=r.stdout;report['ssh_returncode']=r.returncode
except Exception as e:report['error']=str(e)
p=ROOT/'logs/runtime/diagnostic-latest.json';p.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n');print(json.dumps(report,ensure_ascii=False,indent=2));print('报告：'+str(p))
