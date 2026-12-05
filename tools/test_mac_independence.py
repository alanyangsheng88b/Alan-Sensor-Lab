#!/usr/bin/env python3
import sys,json,subprocess,time,urllib.request
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from runtime import ROOT,CFG,ssh_options,target,ensure_ssh
with urllib.request.urlopen('http://127.0.0.1:8765/status',timeout=3) as r:before=json.load(r)
start=time.time();r=subprocess.run(['ssh',*ssh_options(),'-O','exit',target()],capture_output=True);assert r.returncode==0
# This closes only this project's SSH master. RDK service and ESP stay untouched.
time.sleep(8)
ensure_ssh()
cmd="python3 -B -c 'import urllib.request;print(urllib.request.urlopen(\"http://127.0.0.1:8080/status\",timeout=3).read().decode())'"
r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),cmd],capture_output=True,text=True,check=True,timeout=10);after=json.loads(r.stdout)
subprocess.run(['ssh',*ssh_options(),'-O','forward','-L',f"127.0.0.1:{CFG['local_port']}:127.0.0.1:{CFG['remote_port']}",target()],check=True,capture_output=True)
b,a=before['wireless'],after['wireless'];passed=a.get('esp_online') and a.get('session')==b.get('session') and a.get('last_ack_seq',0)>b.get('last_ack_seq',0) and after['frames']>before['frames'] and after['uptime_s']>before['uptime_s']
result={'status':'PASS' if passed else 'FAIL','operation':'close only project SSH master for 8 seconds; reconnect without starting/restarting service','started_unix':start,'before':before,'after':after};(ROOT/'validation/2026-10-23-hotspot/mac-independence.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'status':result['status'],'before_ack':b.get('last_ack_seq'),'after_ack':a.get('last_ack_seq'),'same_rdk_session':a.get('session')==b.get('session'),'esp_online':a.get('esp_online')},ensure_ascii=False))
