"""RDK-local authenticated wireless publishing, independent of the Mac."""
import socket,json,time,threading,secrets,hmac,hashlib,os
from pathlib import Path
ESP_PORT=37865
RDK_PORT=37866
def signature(key,event,ack=False):
 text=('ACK|'+event['session']+'|'+str(event['seq'])) if ack else '|'.join(str(event[k]) for k in ('session','seq','people','frames','model'))
 return hmac.new(key,text.encode(),hashlib.sha256).hexdigest()
def count_sample(p):
 s=p.status()
 if s.get('error') or s.get('model_error') or not s.get('frames'):raise ValueError('检测尚未就绪')
 if s['model']=='tros-body':
  with p.cv:
   i=p.interaction.snapshot(time.monotonic());updated=p.interaction_meta.get('updated_at',0)
  if time.time()-updated>2:raise ValueError('TROS数据已过期')
  n=i['count']
  if type(n) is not int or n!=len(i['people']):raise ValueError('人体会话计数无效')
 else:n=sum(d.get('name')=='person' for d in s['detections'])
 return {'people':n,'frames':s['frames'],'model':s['model']}
class WirelessLink:
 def __init__(self,pipeline,key_path):
  self.p=pipeline;self.key=bytes.fromhex(Path(key_path).read_text().strip())
  if len(self.key)!=32:raise ValueError('无线配对密钥应为32字节')
  self.session=secrets.token_hex(16);self.seq=0;self.lock=threading.Lock();self.last_ack=0
  self.state={'transport':'rdk-wifi-direct','status':'DISCOVERING','acked':0,'rdk_online':True,'esp_online':False}
  self.pose=None
  if os.environ.get('DIGUA_POSE')=='1' or Path(__file__).with_name('pose-v3-enabled').is_file():
   try:
    from pose_wireless import PosePublisher
    self.pose=PosePublisher()
   except Exception as e:self.state['pose_error']=str(e)
  self.thread=threading.Thread(target=self.run,name='esp-wireless',daemon=True)
 def status(self):
  with self.lock:d=dict(self.state)
  d['esp_online']=time.monotonic()-self.last_ack<3 if self.last_ack else False
  d['ack_age_s']=round(time.monotonic()-self.last_ack,2) if self.last_ack else None
  if not d['esp_online'] and d.get('status')=='RUNNING':d['status']='ACK_TIMEOUT'
  return d
 def update(self,**kw):
  with self.lock:self.state.update(kw)
 def run(self):
  try:
   with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
    sock.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1);sock.bind(('',RDK_PORT));sock.settimeout(.08)
    self.update(status='DISCOVERING',udp_port=RDK_PORT)
    pose_peers=set();pose_acked=set();pose_total=0
    peers={};pending={};next_send=next_discover=0;last_frame=None;progress=time.monotonic()
    while not self.p.stop.is_set():
     now=time.monotonic()
     if now>=next_discover:
      try:sock.sendto(json.dumps({'type':'discover','service':'digua-yolo','version':1}).encode(),('255.255.255.255',ESP_PORT))
      except OSError:self.update(status='NETWORK_WAIT',error='网络暂不可用，自动重试')
      next_discover=now+2
     try:
      b,addr=sock.recvfrom(2048);d=json.loads(b)
      if d.get('type')=='discover' and d.get('service')=='digua-yolo' and d.get('version')==1:
       sock.sendto(json.dumps({'type':'rdk','service':'digua-yolo','version':1}).encode(),addr)
      elif d.get('type')=='esp32' and d.get('version')==1 and addr[1]==ESP_PORT:
       if len(peers)<16 or addr in peers:
        peers[addr]=now
        if d.get('pose')==3:pose_peers.add(addr)
      elif d.get('type')=='ack' and d.get('session')==self.session and d.get('status')=='APPLIED' and type(d.get('seq')) is int:
       seq=d['seq'];sample=pending.get(seq)
       if sample and addr in sample['targets'] and hmac.compare_digest(str(d.get('auth','')),signature(self.key,d,True)):
        # Ignore delayed ACK older than already confirmed sample.
        if seq>self.state.get('last_ack_seq',0):
         pose_acked.add(addr)
         self.last_ack=now;self.update(status='RUNNING',esp_host=addr[0],last_ack_seq=seq,last_ack_unix=time.time(),people=sample['event']['people'],rdk_frame=sample['event']['frames'],model=sample['event']['model'],session=self.session,acked=self.state['acked']+1,error=None)
     except (OSError,ValueError,KeyError,TypeError):pass
     if self.pose and pose_peers & pose_acked:
      try:
       pose_targets=[a for a in pose_peers & pose_acked if now-peers.get(a,-99)<12]
       packets=self.pose.packets(self.p,pose_total,self.session,self.key,now,len(pose_targets)) if pose_targets else []
       for packet in packets:
        for addr in pose_targets:
         if now-peers.get(addr,-99)<12:sock.sendto(packet,addr)
       self.update(pose_error=None,pose=dict(self.pose.stats))
      except Exception as e:self.update(pose_error=str(e))  # pose failures never stop original count channel
     if now<next_send:continue
     next_send=now+.5;peers={a:t for a,t in peers.items() if now-t<12}
     pose_peers.intersection_update(peers);pose_acked.intersection_update(peers)
     pending={q:v for q,v in pending.items() if now-v['sent']<3}
     try:
      sample=count_sample(self.p);pose_total=sample['people']
      if sample['frames']!=last_frame:last_frame=sample['frames'];progress=now
      if now-progress>3:raise ValueError('检测帧已停止更新')
      if not peers:self.update(status='DISCOVERING',error=None);continue
      self.seq+=1
      if self.seq>4294967295:raise ValueError('事件序号耗尽，请重启检测服务')
      event=dict(type='event',session=self.session,seq=self.seq,**sample);event['auth']=signature(self.key,event)
      data=json.dumps(event,separators=(',',':')).encode()
      targets=list(peers)
      for a in targets:sock.sendto(data,a)
      pending[self.seq]={'sent':now,'event':event,'targets':targets}
      self.update(last_sent_seq=self.seq,last_sent_people=sample['people'],last_sent_frame=sample['frames'],discovered_peers=len(peers))
     except OSError:self.update(status='NETWORK_WAIT',error='网络暂不可用，自动重试')
     except (ValueError,KeyError,TypeError) as e:self.update(status='SOURCE_NOT_READY',error=str(e))
  except OSError as e:self.update(status='ERROR',error=str(e))
