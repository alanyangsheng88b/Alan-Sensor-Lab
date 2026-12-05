import unittest
from connection_state import guidance
class Guidance(unittest.TestCase):
 def test_unreachable_does_not_invent_power_loss(self):
  d=guidance({'ssh':{},'serial':[]});self.assertNotIn('RDK已断电',d['reason']);self.assertIn('网络未发现',d['reason'])
 def test_pin_mismatch_blocks(self):
  self.assertIn('阻止',guidance({'ssh':{'reachable':True,'fingerprint':False}})['next'])
 def test_key_failure_is_separate(self):
  self.assertEqual(guidance({'ssh':{'fingerprint':True,'authenticated':False}})['state'],'SSH重新认证')
 def test_preview_failure_not_service_restart(self):
  self.assertEqual(guidance({'online':True,'pose':{'error':'unavailable'}})['state'],'恢复预览')
