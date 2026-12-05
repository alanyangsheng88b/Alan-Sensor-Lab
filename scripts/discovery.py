"""Bounded LAN discovery; candidate addresses are never trusted without SSH pinning."""
import socket,json,time,subprocess,re,ipaddress,concurrent.futures
from pathlib import Path
PORT=37866
def udp_candidates(seconds=1.5):
 out=[]
 with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
  s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1);s.settimeout(.2)
  s.sendto(json.dumps({'type':'discover','service':'digua-yolo','version':1}).encode(),('255.255.255.255',PORT));end=time.monotonic()+seconds
  while time.monotonic()<end:
   try:
    b,a=s.recvfrom(2048);d=json.loads(b)
    if d.get('type')=='rdk' and d.get('service')=='digua-yolo' and d.get('version')==1:out.append(a[0])
   except (socket.timeout,ValueError):pass
 return out
def verify(host,fingerprint,known_file):
 try:
  ipaddress.IPv4Address(host)
  p=subprocess.run(['ssh-keyscan','-T','2','-t','ed25519',host],capture_output=True,text=True,timeout=4)
  lines=[x for x in p.stdout.splitlines() if x and not x.startswith('#')]
  if not lines:return False
  # ssh-keygen accepts public-key lines on stdin, no temp race across candidates.
  q=subprocess.run(['ssh-keygen','-lf','-'],input='\n'.join(lines)+'\n',capture_output=True,text=True,timeout=3)
  if q.returncode or not q.stdout.strip() or any(x.split()[1]!=fingerprint for x in q.stdout.splitlines()):return False
  known_file.write_text('\n'.join(lines)+'\n');return True
 except (ValueError,OSError,subprocess.SubprocessError):return False
def find(cfg,run):
 known=run/'known_hosts'
 if verify(cfg['host'],cfg['fingerprint'],known):return cfg['host']
 candidates=udp_candidates()
 try:
  text=subprocess.run(['arp','-an'],capture_output=True,text=True,timeout=3).stdout
  candidates+=re.findall(r'\((\d+\.\d+\.\d+\.\d+)\) at (?!\(incomplete\)|ff:ff)',text)
 except (OSError,subprocess.SubprocessError):pass
 candidates=list(dict.fromkeys(candidates))[:32]
 # Each probe has its own file; only a matching pin is promoted.
 def probe(host):
  f=run/('discovery-'+host+'.pub');ok=verify(host,cfg['fingerprint'],f)
  if ok:return host,f.read_text()
 with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
  for result in ex.map(probe,candidates):
   if result:
    known.write_text(result[1]);return result[0]
 raise RuntimeError('未找到指纹匹配的RDK。请通过“配置设备网络.command”连接新网络；访客网络需允许设备互通。')
