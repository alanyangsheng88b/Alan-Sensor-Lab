#!/usr/bin/env python3
"""Real, reversible 8s RDK Wi-Fi interruption; restore radio even on failure."""
import sys,json,time,subprocess,urllib.request,shlex,secrets
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from runtime import ROOT,RUN,CFG,ssh_options,target,ensure_ssh
with urllib.request.urlopen('http://127.0.0.1:8765/status',timeout=3) as r:before=json.load(r)
tag=secrets.token_hex(5);script='/run/digua-yolo/wifi-cycle-'+tag+'.sh';log=script+'.log'
text="#!/bin/sh\ntrap 'nmcli radio wifi on >/dev/null 2>&1' EXIT\nsleep 2\nnmcli radio wifi off || exit 1\necho WIFI_OFF\nsleep 8\nnmcli radio wifi on || exit 1\necho WIFI_ON\n"
subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),'umask 077; cat > '+shlex.quote(script)+'; nohup sudo -n sh '+shlex.quote(script)+' > '+shlex.quote(log)+' 2>&1 < /dev/null &'],input=text.encode(),capture_output=True,check=True,timeout=10)
base=['ssh','-F','/dev/null','-S','none','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile="'+str(RUN/'known_hosts')+'"','-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','ConnectTimeout=2','-i',str(ROOT/'.private/ssh/rdk_ed25519'),target()]
start=time.monotonic();failures=0;after=None;output=''
for _ in range(30):
 time.sleep(2)
 try:
  cmd="cat "+shlex.quote(log)+"; python3 -B -c 'import urllib.request;print(urllib.request.urlopen(\"http://127.0.0.1:8080/status\",timeout=2).read().decode())'"
  r=subprocess.run(base+[cmd],capture_output=True,text=True,timeout=5)
  if r.returncode:failures+=1;continue
  lines=r.stdout.strip().splitlines();output=r.stdout
  if 'WIFI_ON' in lines:
   candidate=json.loads(lines[-1]);w=candidate['wireless']
   if w.get('esp_online') and w.get('last_ack_seq',0)>before['wireless'].get('last_ack_seq',0):after=candidate;break
 except (OSError,ValueError,subprocess.SubprocessError):failures+=1
passed=bool(after and failures and after['wireless']['session']==before['wireless']['session'])
result={'status':'PASS' if passed else 'NOT_VERIFIED','real_radio_off_seconds':8,'unreachable_ssh_probes':failures,'elapsed_seconds':round(time.monotonic()-start,2),'radio_log':output,'before':before,'after':after,'no_service_restart_used':True}
(ROOT/'validation/2026-10-23-hotspot/wifi-recovery.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k not in ('before','after','radio_log')},ensure_ascii=False))
# Restore preview forwarding without starting the board service.
if after:
 ensure_ssh();subprocess.run(['ssh',*ssh_options(),'-O','forward','-L',f"127.0.0.1:{CFG['local_port']}:127.0.0.1:{CFG['remote_port']}",target()],capture_output=True)
