#!/usr/bin/env python3
from pathlib import Path
import subprocess,json,shlex,os,signal
from runtime import ROOT,RUN,CFG,ssh_options
if CFG.get('wireless_enabled'):
 from wireless_preview import stop
 stop();raise SystemExit(0)
base=RUN;p=base/'rdk-preview-state.json'
if not p.exists():raise SystemExit('没有本次预览的运行记录。')
s=json.loads(p.read_text());pid=s.get('remote_pid')
if not pid:raise SystemExit('没有可核验的预览进程PID，未结束任何进程。')
cmd=['ssh',*ssh_options(),'-o','BatchMode=yes',f'sunrise@{s["host"]}']
code="import pathlib,os,signal; p=pathlib.Path('/proc/"+str(int(pid))+"/cmdline'); c=p.read_bytes() if p.exists() else b''; assert not c or (b'yolo_stream.py' in c and "+repr(s['rdk_ram_output'].encode())+" in c), 'PID no longer belongs to this preview'; os.kill("+str(int(pid))+",signal.SIGTERM) if c else None"
subprocess.run(cmd+['python3 -B -c '+shlex.quote(code)],check=True)
subprocess.run(cmd[:-1]+['-O','cancel','-L',f'127.0.0.1:{CFG["local_port"]}:127.0.0.1:{CFG["remote_port"]}',cmd[-1]],capture_output=True)
try:
 localcmd=subprocess.check_output(['ps','-p',str(s['local_ssh_pid']),'-o','command='],text=True)
 if 'ssh' in localcmd and s['rdk_ram_output'] in localcmd:os.kill(s['local_ssh_pid'],signal.SIGTERM)
except (ProcessLookupError,subprocess.CalledProcessError):pass
s['status']='STOPPED';p.write_text(json.dumps(s,indent=2)+'\n');print('已停止本次预览和转发。')
