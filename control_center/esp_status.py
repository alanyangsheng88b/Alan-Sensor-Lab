"""Read-only UDP presence probe. Discovery is not authenticated pose acceptance."""
import socket,json,time,subprocess,re,ipaddress
ESP_ID='REPLACE_WITH_VERIFIED_SCREEN_MAC'
def probe():
 result={'discovered':False,'id':ESP_ID,'checked':time.time(),'ip':None,'ssid':None,'gateway':None,'pose_hz':None,'screen_verified':False}
 with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
  s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1);s.settimeout(.2)
  request=json.dumps({'type':'discover','service':'digua-yolo','version':1}).encode()
  s.sendto(request,('255.255.255.255',37865))
  # Some hotspots filter broadcast; use only the known screen MAC's ARP address.
  try:
   arp=subprocess.run(['arp','-an'],capture_output=True,text=True,timeout=2).stdout
   for ip,mac in re.findall(r'\(([0-9.]+)\) at ([0-9a-f:]+) ',arp,re.I):
    if ':'.join(f'{int(x,16):02x}' for x in mac.split(':'))==ESP_ID:s.sendto(request,(str(ipaddress.IPv4Address(ip)),37865))
  except (OSError,ValueError,subprocess.TimeoutExpired):pass
  end=time.monotonic()+1.2
  while time.monotonic()<end:
   try:
    data,addr=s.recvfrom(2048);reply=json.loads(data)
    if reply.get('type')=='esp32' and reply.get('service')=='digua-yolo' and reply.get('version')==1 and reply.get('id','').lower()==ESP_ID and addr[1]==37865:
     result.update(discovered=True,ip=addr[0],protocol='UDP discover + HMAC ACK / DGP4',discovery_authenticated=False);break
   except (TimeoutError,ValueError):pass
 return result

def summarize(presence,wireless,rdk_online):
 result=dict(presence);wireless=wireless or {}
 online=rdk_online and wireless.get('esp_online') is True and isinstance(wireless.get('ack_age_s'),(int,float)) and 0<=wireless['ack_age_s']<3
 result.update(link_online=bool(online),ack_age_s=wireless.get('ack_age_s') if rdk_online else None,last_sent_seq=wireless.get('last_sent_seq') if rdk_online else None,last_ack_seq=wireless.get('last_ack_seq') if rdk_online else None)
 if online and wireless.get('esp_host'):
  result['ip']=wireless['esp_host'];result['ip_source']='RDK认证ACK'
 else:result['ip_source']='未认证UDP发现'
 result['message']='RDK认证ACK新鲜；实屏骨骼仍需目视确认' if online else 'ESP有发现响应，但RDK未证实认证联动；先核对两端SSID和网络互通' if presence.get('discovered') else '尚未发现屏幕；检查供电和2.4GHz网络'
 return result

def pose_readiness(pose, services, sender_age):
 """Separate a running detector from fresh V4.6 posture output."""
 active={}
 for block in services.split('\n\n'):
  fields=dict(line.split('=',1) for line in block.splitlines() if '=' in line)
  active[fields.get('Id')]=fields.get('ActiveState')=='active'
 ready=(pose.get('model')=='tros-body' and not pose.get('error')
        and active.get('digua-yolo.service') and active.get('digua-pose-v46.service')
        and isinstance(sender_age,(int,float)) and 0<=sender_age<3)
 return {'ready':bool(ready),'message':'59点姿态服务运行中' if ready else '姿态未就绪：检查TROS模型、V4.6服务和发送数据新鲜度'}
