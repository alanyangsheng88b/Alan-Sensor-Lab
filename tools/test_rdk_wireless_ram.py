#!/usr/bin/env python3
"""Run candidate in private RDK RAM only; original deployment stays untouched."""
import sys,subprocess,shlex,time,json,re,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from runtime import ROOT,RUN,LOGS,CFG,ssh_options,target,ensure_ssh
from install_wireless import bundle
ensure_ssh();release,data,_=bundle();ram='/dev/shm/digua-wireless-'+uuid.uuid4().hex[:10]
r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),'umask 077; mkdir '+shlex.quote(ram)+'; tar xzf - -C '+shlex.quote(ram)+'; cd '+shlex.quote(ram)+'; sha256sum -c SHA256SUMS'],input=data,capture_output=True,check=True);print(r.stdout.decode())
remote='printf \'CANDIDATE_PID=%s\\n\' "$$"; export DIGUA_RUNTIME_DIR='+shlex.quote(ram)+'/runtime; exec env PYTHONDONTWRITEBYTECODE=1 python3 -B -u '+shlex.quote(ram+'/yolo_stream.py')+' --port 8080 --model yolov5 --wireless-key '+shlex.quote(ram+'/.pair-key')+' --output '+shlex.quote(ram+'/runtime/preview')
log=LOGS/'wireless-candidate.log'
with log.open('wb') as f:p=subprocess.Popen(['ssh',*ssh_options(),'-T','-o','BatchMode=yes','-o','ExitOnForwardFailure=yes','-L','127.0.0.1:8765:127.0.0.1:8080',target(),remote],stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
state={'local_pid':p.pid,'ram':ram,'host':CFG['host'],'release':release}
for _ in range(20):
 m=re.search(r'^CANDIDATE_PID=(\d+)',log.read_text(errors='replace'),re.M)
 if m:state['remote_pid']=int(m.group(1));break
 if p.poll() is not None:raise RuntimeError('候选预览启动失败，请查看日志')
 time.sleep(.2)
(RUN/'wireless-candidate.json').write_text(json.dumps(state,indent=2)+'\n');print(json.dumps(state))
