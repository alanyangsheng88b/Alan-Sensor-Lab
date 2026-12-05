#!/usr/bin/env python3
"""Authorized real reboot acceptance; no simulated source or persistent config edits."""
import sys,subprocess,time,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from runtime import ROOT,CFG,RUN,ssh_options,target
from discovery import verify
base=['ssh','-F','/dev/null','-S','none','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile="'+str(RUN/'known_hosts')+'"','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','ConnectTimeout=2','-i',str(ROOT/'.private/ssh/rdk_ed25519'),target()]
before=subprocess.check_output(base+['cat /proc/sys/kernel/random/boot_id'],text=True,timeout=6).strip()
subprocess.run(base+['sudo -n systemctl reboot'],capture_output=True,timeout=10)
start=time.monotonic();result={'before_boot_id':before,'reboot_requested':True,'status':'WAITING'}
for _ in range(60):
 time.sleep(2)
 try:
  r=subprocess.run(base+["cat /proc/sys/kernel/random/boot_id; systemctl is-active digua-yolo.service; python3 -B -c 'import urllib.request;print(urllib.request.urlopen(\"http://127.0.0.1:8080/status\",timeout=2).read().decode())'"],capture_output=True,text=True,timeout=7)
  lines=r.stdout.strip().splitlines()
  if len(lines)>=3 and lines[0]!=before and lines[1]=='active':
   s=json.loads(lines[-1])
   if s.get('frames',0)>2 and not s.get('error'):
    result.update(status='PASS',after_boot_id=lines[0],elapsed_seconds=round(time.monotonic()-start,2),fresh_public_key_auth=True,service_started_without_mac_command=True,rdk_status=s);break
 except (OSError,ValueError,subprocess.SubprocessError):pass
else:result.update(status='NOT_RECOVERED',elapsed_seconds=round(time.monotonic()-start,2))
(ROOT/'validation/2026-10-22-wireless/rdk-reboot.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False,indent=2))
