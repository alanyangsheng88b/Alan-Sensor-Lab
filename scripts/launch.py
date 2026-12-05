#!/usr/bin/env python3
"""Daily launcher: existing RDK preview + continuous ESP bridge. Never deploys/flashes."""
import argparse,subprocess,json,sys,time,urllib.request,fcntl
from runtime import ROOT,RUN,CFG,PYTHON,URL,ensure_ssh

def step(name):subprocess.run([str(PYTHON),str(ROOT/'scripts'/name)],check=True)
def status():
 try:
  with urllib.request.urlopen(URL+'/status',timeout=3) as r:p=json.load(r)
 except OSError:p={'error':'预览未运行或连接中断'}
 f=RUN/'live-bridge-state.json';b=json.loads(f.read_text()) if f.exists() else {'status':'STOPPED'}
 if CFG.get('wireless_enabled'):b=p.get('wireless',{'status':'OFFLINE','esp_online':False})
 return {'url':URL,'rdk_host':CFG['host'],'esp_port':CFG['esp32_port'],'preview':p,'bridge':b}
def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('action',choices=['start','stop','status','open','login'],nargs='?',default='start');ap.add_argument('--json',action='store_true');ap.add_argument('--no-browser',action='store_true');ap.add_argument('--preview-only',action='store_true');a=ap.parse_args()
 if a.action=='status':
  d=status()
  if a.json:print(json.dumps(d,ensure_ascii=False,indent=2))
  else:
   p=d['preview'];b=d['bridge'];age=time.time()-b.get('last_ack_unix',0)
   print('预览：'+('运行中' if not p.get('error') else '未运行/连接中断')+' '+URL)
   print('模型：'+str(p.get('model','未知'))+'；帧号：'+str(p.get('frames','未知')))
   print('持续联动：'+('运行中' if (b.get('esp_online') if CFG.get('wireless_enabled') else b.get('status')=='RUNNING' and age<4) else '未运行/ACK过期'))
   print('最近已发送人数：'+str(b.get('people','未知'))+'；ACK序号：'+str(b.get('last_ack_seq',b.get('last_seq','无'))))
   if b.get('error'):print('提示：'+b['error'])
   print('配置：'+str(ROOT/'connection.json')+'；日志：'+str(ROOT/'logs/runtime'))
  return
 if a.action=='login':ensure_ssh();print('RDK SSH会话已就绪。');return
 lock=(RUN/'launcher.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX)
 if a.action=='open':a.action='start'
 if a.action=='stop':
  current=status()['preview']
  if not current.get('error'):
   CFG['default_model']=current.get('model','yolov5');CFG['rotation']=current.get('rotation',0)
   (ROOT/'connection.json').write_text(json.dumps(CFG,ensure_ascii=False,indent=2)+'\n')
  if not CFG.get('wireless_enabled'):step('stop_bridge.py')
  state=RUN/'rdk-preview-state.json'
  if state.exists() and json.loads(state.read_text()).get('status')!='STOPPED':ensure_ssh();step('stop_preview.py')
  print('本项目检测和预览已停止。');return
 already_running=not status()['preview'].get('error')
 ensure_ssh();step('start_preview.py')
 desired=CFG.get('default_model','yolov5')
 if not already_running and status()['preview'].get('model')!=desired:
  req=urllib.request.Request(URL+'/model?name='+desired,method='POST')
  with urllib.request.urlopen(req,timeout=5) as r:r.read()
  for _ in range(50):
   s=status()['preview']
   if s.get('model')==desired and not s.get('model_error'):break
   time.sleep(.4)
 if not a.preview_only and not CFG.get('wireless_enabled'):step('start_bridge.py')
 print('实时预览：'+URL+'；持续联动'+('未启用' if a.preview_only else'已启动'),flush=True)
 if not a.no_browser:subprocess.run(['open',URL],check=True)
if __name__=='__main__':
 try:main()
 except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as e:print('运行失败：'+str(e),file=sys.stderr);sys.exit(1)
