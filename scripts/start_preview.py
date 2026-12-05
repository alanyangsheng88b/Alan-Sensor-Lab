#!/usr/bin/env python3
from pathlib import Path
import subprocess,os,json,time,re,shlex,urllib.request,uuid
from runtime import ROOT,RUN,LOGS,CFG,CONTROL,URL,ssh_options
if CFG.get('wireless_enabled'):
 from wireless_preview import start
 start();raise SystemExit(0)
base=RUN;statefile=base/'rdk-preview-state.json'
url=URL
def status():
 with urllib.request.urlopen(url+'/status',timeout=2) as r:return json.load(r)
try:
 data=status()
 if not data.get('error') and data.get('frames',0)>0:
  print('Preview already running: '+url);raise SystemExit(0)
except (OSError,ValueError):pass
sock=str(CONTROL)
if not Path(sock).is_socket():raise SystemExit('SSH认证已过期：请双击项目根目录的启动实时检测.command。')
ram='/dev/shm/rdk-mac-preview-'+uuid.uuid4().hex[:10]
remote='printf \'RDK_PREVIEW_PID=%s\n\' "$$"; exec env PYTHONDONTWRITEBYTECODE=1 python3 -B -u '+shlex.quote(CFG['remote_dir']+'/yolo_stream.py')+' --port '+str(CFG['remote_port'])+' --rotate '+str(CFG.get('rotation',0))+' --output '+shlex.quote(ram)
cmd=['ssh',*ssh_options(),'-T','-o','BatchMode=yes','-o','ExitOnForwardFailure=yes','-L',f"127.0.0.1:{CFG['local_port']}:127.0.0.1:{CFG['remote_port']}",CFG.get('user','sunrise')+'@'+CFG['host'],remote]
log=LOGS/'rdk-preview-process.log'
with log.open('wb') as stream:p=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
state={'host':CFG['host'],'url':url,'local_ssh_pid':p.pid,'rdk_ram_output':ram,'remote_pid':None,'started_unix':time.time(),'persistent_rdk_files_modified':False}
statefile.write_text(json.dumps(state,indent=2)+'\n')
for _ in range(50):
 text=log.read_text(errors='replace');m=re.search(r'^RDK_PREVIEW_PID=(\d+)',text,re.M)
 if m:state['remote_pid']=int(m.group(1))
 statefile.write_text(json.dumps(state,indent=2)+'\n')
 if p.poll() is not None:raise SystemExit('预览启动失败，请查看rdk-preview-process.log')
 try:
  data=status()
  if data.get('error'):raise RuntimeError(data['error'])
  if data.get('frames',0)>0:
   state['status']='RUNNING';state['verified_status']=data;statefile.write_text(json.dumps(state,indent=2)+'\n')
   print(json.dumps({'url':url,'frames':data['frames'],'fps':data.get('fps'),'detections':data.get('detections'),'status':'RUNNING'},ensure_ascii=False));break
 except OSError:pass
 time.sleep(.4)
else:raise SystemExit('预览未在规定时间就绪，请查看进程日志。')
