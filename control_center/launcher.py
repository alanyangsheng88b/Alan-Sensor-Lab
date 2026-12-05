"""Single-owner launch/reuse/stop; no credentials in browser URLs."""
import fcntl,json,os,subprocess,sys,time,urllib.request,plistlib,ssl,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];URL='http://127.0.0.1:8747'
def health():
 try:
  with urllib.request.urlopen(URL+'/healthz',timeout=1) as r:return json.load(r)=={'service':'alan-v47','version':2}
 except Exception:return False
def main():
 os.chdir(ROOT);run=ROOT/'.run';run.mkdir(exist_ok=True)
 with (run/'control-center-launch.lock').open('w') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX)
  if len(sys.argv)>1 and sys.argv[1] in ('stop','restart') and health():
   req=urllib.request.Request(URL+'/api/gateway-stop',data=b'{}',headers={'Origin':URL,'Content-Type':'application/json'})
   urllib.request.urlopen(req,timeout=3).close()
   for _ in range(50):
    if not health():break
    time.sleep(.1)
  if len(sys.argv)>1 and sys.argv[1]=='stop':print('控制中心已关闭，RDK生产服务不受影响。');return
  if not health():
   py=ROOT/'.venv/bin/python'
   if not py.exists():raise RuntimeError('项目.venv不存在，请恢复项目Python环境。')
   if subprocess.run([str(py),'-c','import aiohttp,serial'],capture_output=True).returncode:
    subprocess.run([str(py),'-m','pip','install','-r','control_center/requirements.txt','pyserial==3.5'],check=True)
   cert=ROOT/'.private/control-center';cert.mkdir(parents=True,mode=0o700,exist_ok=True)
   if not (cert/'cert.pem').exists():raise RuntimeError('缺少iPhone HTTPS证书，请按control_center/README.md生成证书。')
   # Public certificate profile only. Installation and trust are always user actions.
   der=ssl.PEM_cert_to_DER_cert((cert/'cert.pem').read_text())
   payload={'PayloadType':'com.apple.security.root','PayloadVersion':1,'PayloadIdentifier':'cn.alan.gateway.cert','PayloadUUID':str(uuid.uuid4()),'PayloadDisplayName':'Alan Mac Gateway','PayloadContent':der}
   profile={'PayloadType':'Configuration','PayloadVersion':1,'PayloadIdentifier':'cn.alan.gateway','PayloadUUID':str(uuid.uuid4()),'PayloadDisplayName':'Alan Gateway HTTPS Trust','PayloadContent':[payload]}
   (cert/'iphone.mobileconfig').write_bytes(plistlib.dumps(profile))
   log=ROOT/'logs/runtime/control-center.log';log.parent.mkdir(parents=True,exist_ok=True)
   with log.open('ab') as output:
    p=subprocess.Popen([str(py),'control_center/server.py','--bind','0.0.0.0'],stdin=subprocess.DEVNULL,stdout=output,stderr=output,start_new_session=True)
   for _ in range(100):
    if health():break
    if p.poll() is not None:raise RuntimeError('网关未启动，8747/8748可能被占用；查看logs/runtime/control-center.log。旧版网关请先关闭。')
    time.sleep(.2)
   else:raise RuntimeError('网关启动超时，查看logs/runtime/control-center.log。')
  # Every double-click reconnects, including when an existing gateway is reused.
  try:
   req=urllib.request.Request(URL+'/api/connect',data=b'{}',headers={'Origin':URL,'Content-Type':'application/json'})
   with urllib.request.urlopen(req,timeout=75) as response:print(json.load(response)['output'].strip())
   deadline=time.monotonic()+40
   while time.monotonic()<deadline:
    try:
     with urllib.request.urlopen(URL+'/api/status',timeout=8) as response:state=json.load(response)
     if state.get('pose_readiness',{}).get('ready') and state.get('esp32',{}).get('link_online'):
      print('Mac ↔ RDK ↔ ESP32 已连接，姿态发送与认证ACK正常。');break
    except Exception:pass
    time.sleep(2)
   else:print('姿态或ESP尚未就绪，请查看页面设备状态；网关会继续自动重连。')
  except Exception as e:print('设备暂未连接，控制中心会继续自动发现：'+str(e))
  subprocess.run(['open',URL+'/#dashboard'],check=True);print('已在默认浏览器打开控制中心；重复双击会复用当前网关。')
if __name__=='__main__':
 try:main()
 except Exception as e:print('启动失败：'+str(e));input('请修复上述问题后重试。按回车关闭。');sys.exit(1)
