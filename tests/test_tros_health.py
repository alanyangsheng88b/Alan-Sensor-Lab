import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from tros_health import spin_cycle,Recovery,Inflight
class SchedulingTest(unittest.TestCase):
 def test_overrun_still_drains_ros(self):
  events=[]
  self.assertEqual(spin_cycle(lambda t:events.append(('spin',t)),lambda:events.append('flush'),1,clock=lambda:2),1)
  self.assertEqual(events,[('spin',0.),'flush'])
 def test_shutdown_does_not_spin(self):
  self.assertEqual(spin_cycle(lambda t:self.fail(),lambda:self.fail(),1,running=lambda:False),0)
 def test_bounded_dispatch(self):
  self.assertEqual(spin_cycle(lambda t:None,lambda:None,1,clock=lambda:0),64)
 def test_recovery_is_bounded(self):
  r=Recovery();self.assertFalse(r.failed('stall',0));r.failed('stall',1);self.assertTrue(r.failed('stall',2));self.assertTrue(r.retry(0));self.assertFalse(r.retry(1));self.assertTrue(r.retry(30));self.assertTrue(r.retry(100));self.assertFalse(r.retry(1000));r.healthy();self.assertEqual(r.failures,0)

class QueueTest(unittest.TestCase):
 def test_backpressure_and_bounded_expiry(self):
  q=Inflight();[q.publish(str(i),0) for i in range(3)]
  self.assertFalse(q.room(1))
  with self.assertRaises(ValueError):q.publish('overflow',1)
  q.completed('1');self.assertTrue(q.room(1));q.publish('next',1)
  self.assertTrue(q.room(2.1));self.assertEqual(q.expired,2);self.assertEqual(list(q.pending),['next'])

class RevisionTest(unittest.TestCase):
 def test_real_hand_can_upgrade_same_frame_once(self):
  from tros_health import ResultOrder
  o=ResultOrder();self.assertTrue(o.accept('1','body_fallback'));self.assertTrue(o.accept('1','gesture'));self.assertEqual(o.revision,1);self.assertFalse(o.accept('1','gesture'))
 def test_old_hand_never_rewinds_new_body(self):
  from tros_health import ResultOrder
  o=ResultOrder();o.accept('2','body_fallback');self.assertFalse(o.accept('1','gesture'));self.assertEqual(o.latest,2);self.assertEqual(o.late_drops,1)
