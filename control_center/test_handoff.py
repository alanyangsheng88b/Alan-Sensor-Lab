import time,unittest
from handoff import describe
class Handoff(unittest.TestCase):
 def test_same_wifi_name_cannot_replace_authentication(self):
  d=describe('192.0.2.10',[('192.168.1.6','0xffffff00')],{'checked':time.time(),'reachable':False})
  self.assertFalse(d['ready']);self.assertIn('不在同一子网',d['message'])
 def test_all_checks_required(self):
  check={'host':'192.0.2.10','checked':time.time(),'reachable':True,'fingerprint':True,'authenticated':True,'video':False}
  self.assertFalse(describe('192.0.2.10',[],check)['ready'])
  check['video']=True;self.assertTrue(describe('192.0.2.10',[],check)['ready'])
 def test_old_success_expires(self):
  check={k:True for k in ('reachable','fingerprint','authenticated','video')};check['host']='192.0.2.10';check['checked']=time.time()-31
  self.assertFalse(describe('192.0.2.10',[],check)['ready'])

class ChangedAddress(unittest.TestCase):
 def test_old_host_proof_does_not_authorize_new_host(self):
  check={'host':'192.0.2.10','checked':time.time(),**{k:True for k in ('reachable','fingerprint','authenticated','video')}}
  self.assertFalse(describe('192.168.1.10',[],check)['ready'])
