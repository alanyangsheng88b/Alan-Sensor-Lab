"""Manage the installed independent RDK service and this Mac's pinned SSH tunnel."""
import json,time,subprocess,urllib.request
from runtime import CFG,RUN,URL,ssh_options,target
STATE=RUN/'rdk-preview-state.json'
def remote(*args):return subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),*args],check=True,capture_output=True,text=True)
def start():
 # No uploads, package installation, network edits or firmware operations here.
 remote('sudo -n systemctl start digua-yolo.service')
 if CFG.get('voice_enabled'):remote('sudo -n systemctl start digua-yolo-voice.service')
 check=subprocess.run(['ssh',*ssh_options(),'-O','forward','-L',f"127.0.0.1:{CFG['local_port']}:127.0.0.1:{CFG['remote_port']}",target()],capture_output=True,text=True)
 if check.returncode:
  try:
   with urllib.request.urlopen(URL+'/status',timeout=2) as r:data=json.load(r)
   if 'wireless' not in data:raise RuntimeError('本机预览端口被其他程序占用')
  except OSError:raise RuntimeError('SSH本机转发失败：'+check.stderr.strip())
 for _ in range(100):
  try:
   with urllib.request.urlopen(URL+'/status',timeout=2) as r:data=json.load(r)
   if data.get('frames',0)>0 and not data.get('error'):
    STATE.write_text(json.dumps({'mode':'wireless-service','status':'RUNNING','host':CFG['host'],'url':URL,'started_unix':time.time(),'service':'digua-yolo.service'},indent=2)+'\n');print('RDK独立服务和预览隧道已就绪。');return
  except OSError:pass
  time.sleep(.4)
 raise RuntimeError('RDK服务未及时产生画面，请运行故障诊断查看服务日志')
def stop():
 remote('sudo -n systemctl stop digua-yolo.service')
 subprocess.run(['ssh',*ssh_options(),'-O','cancel','-L',f"127.0.0.1:{CFG['local_port']}:127.0.0.1:{CFG['remote_port']}",target()],capture_output=True)
 STATE.write_text(json.dumps({'mode':'wireless-service','status':'STOPPED','host':CFG['host']},indent=2)+'\n');print('检测服务及本机转发已停止；开机自启设置保留。')
