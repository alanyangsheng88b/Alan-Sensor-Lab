"""Software-only UDP protocol tests; not camera/display acceptance."""
import unittest,sys,tempfile,threading,socket,json,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from wireless_link import WirelessLink,signature,ESP_PORT,RDK_PORT,count_sample
class Pipeline:
 def __init__(self):self.stop=threading.Event();self.cv=threading.Condition();self.frame=1
 def status(self):self.frame+=1;return {'model':'yolov5','frames':self.frame,'detections':[{'name':'person'},{'name':'hand'},{'name':'person'}]}
class TestWireless(unittest.TestCase):
 def test_udp_ack_must_be_authenticated_and_match_pending(self):
  with tempfile.TemporaryDirectory() as d,socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
   key=b'k'*32;f=Path(d)/'key';f.write_text(key.hex());p=Pipeline();w=WirelessLink(p,f)
   peer.bind(('127.0.0.1',ESP_PORT));peer.settimeout(3);w.thread.start()
   try:
    time.sleep(.15);peer.sendto(b'{"type":"esp32","version":1}',('127.0.0.1',RDK_PORT))
    b,addr=peer.recvfrom(2048);e=json.loads(b)
    self.assertEqual(e['people'],2);self.assertEqual(e['auth'],signature(key,e));self.assertFalse(w.status()['esp_online'])
    ack={'type':'ack','session':e['session'],'seq':e['seq'],'status':'APPLIED','auth':'0'*64};peer.sendto(json.dumps(ack).encode(),addr);time.sleep(.15);self.assertFalse(w.status()['esp_online'])
    ack['auth']=signature(key,ack,True);peer.sendto(json.dumps(ack).encode(),addr)
    end=time.monotonic()+1
    while not w.status()['esp_online'] and time.monotonic()<end:time.sleep(.03)
    self.assertTrue(w.status()['esp_online']);self.assertEqual(w.status()['people'],2)
    ack['seq']+=100;ack['auth']=signature(key,ack,True);peer.sendto(json.dumps(ack).encode(),addr);time.sleep(.15);self.assertEqual(w.status()['last_ack_seq'],e['seq'])
   finally:p.stop.set();w.thread.join(2)
 def test_network_unavailable_during_boot_recovers_without_restart(self):
  import wireless_link as module
  from types import SimpleNamespace
  from unittest.mock import patch
  original=socket.socket
  class NetworkSocket:
   failed=False
   def __init__(self,*args):self.sock=original(*args)
   def __getattr__(self,n):return getattr(self.sock,n)
   def __enter__(self):return self
   def __exit__(self,*args):self.sock.close()
   def sendto(self,b,a):
    if a[0]=='255.255.255.255' and not NetworkSocket.failed:
     NetworkSocket.failed=True;raise OSError(51,'Network is unreachable')
    return self.sock.sendto(b,a)
  shim=SimpleNamespace(socket=NetworkSocket,AF_INET=socket.AF_INET,SOCK_DGRAM=socket.SOCK_DGRAM,SOL_SOCKET=socket.SOL_SOCKET,SO_BROADCAST=socket.SO_BROADCAST)
  with tempfile.TemporaryDirectory() as d,original(socket.AF_INET,socket.SOCK_DGRAM) as peer,patch.object(module,'socket',shim):
   key=b'k'*32;f=Path(d)/'key';f.write_text(key.hex());p=Pipeline();w=WirelessLink(p,f);peer.bind(('127.0.0.1',ESP_PORT));peer.settimeout(3);w.thread.start()
   try:
    time.sleep(.15);self.assertTrue(NetworkSocket.failed);self.assertTrue(w.thread.is_alive())
    peer.sendto(b'{"type":"esp32","version":1}',('127.0.0.1',RDK_PORT));b,addr=peer.recvfrom(2048);e=json.loads(b)
    ack={'type':'ack','session':e['session'],'seq':e['seq'],'status':'APPLIED'};ack['auth']=signature(key,ack,True);peer.sendto(json.dumps(ack).encode(),addr)
    end=time.monotonic()+1
    while not w.status()['esp_online'] and time.monotonic()<end:time.sleep(.03)
    self.assertTrue(w.status()['esp_online'])
   finally:p.stop.set();w.thread.join(2)
 def test_source_errors_do_not_become_zero_people(self):
  p=Pipeline();p.status=lambda:{'error':'camera unplugged'}
  with self.assertRaises(ValueError):count_sample(p)
if __name__=='__main__':unittest.main()
