import importlib.util,json,tempfile,time,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('health',Path(__file__).parents[1]/'scripts/health_monitor.py');h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)

class HealthTests(unittest.TestCase):
 def status(self):
  return {'model':'tros-body','frames':3,'capture_id':4,'published_unix':time.time(),'fps':9.7,'wireless':{'esp_online':True,'ack_age_s':.2},'detections':[{'name':'PRIVATE'}],'password':'SECRET','model_error':'SECRET_TOKEN'}
 def test_no_private_data_and_fresh(self):
  with tempfile.TemporaryDirectory() as d:
   m=h.HealthMonitor(lambda:(self.status(),time.monotonic(),{}),d,system=lambda:{})
   x=m.sample();self.assertEqual(x['modules']['inference']['state'],'正常');self.assertNotIn('SECRET',json.dumps(x));self.assertNotIn('PRIVATE',json.dumps(x));self.assertIsNone(x['modules']['hands']['esp_rendered_hands'])
 def test_stale_alive_process_is_fault(self):
  with tempfile.TemporaryDirectory() as d:
   m=h.HealthMonitor(lambda:(self.status(),time.monotonic(),{}),d,system=lambda:{})
   m.sample();m.previous_frame['inference']=(3,time.monotonic()-5)
   self.assertEqual(m.sample()['modules']['inference']['state'],'故障')
 def test_frame_published_during_snapshot_is_fresh(self):
  def snapshot():
   time.sleep(.01)
   s=self.status();s['published_monotonic']=time.monotonic()
   return s,time.monotonic(),{}
  with tempfile.TemporaryDirectory() as d:
   m=h.HealthMonitor(snapshot,d,system=lambda:{})
   self.assertEqual(m.sample()['modules']['inference']['state'],'正常')
 def test_yolo_degradation(self):
  s=self.status();s['model']='yolov5';s['fps']=30
  self.assertEqual(h.classify(s,time.monotonic(),time.monotonic())['inference']['state'],'降级')
 def test_ack_expired(self):
  s=self.status();s['wireless']['ack_age_s']=4
  self.assertEqual(h.classify(s,time.monotonic(),time.monotonic())['wireless']['state'],'故障')
 def test_camera_disconnected(self):
  self.assertEqual(h.classify(self.status(),time.monotonic(),time.monotonic()-10)['camera']['state'],'故障')
 def test_fault_recovery_deduplicated_persistent(self):
  with tempfile.TemporaryDirectory() as d:
   m=h.HealthMonitor(lambda:None,d,system=lambda:{})
   for state in ['正常','故障','故障','正常']:m.event('camera',state,time.time())
   self.assertEqual(len(m.events),3);self.assertEqual(m.failures['camera'],1);self.assertIsNotNone(m.events[-1]['duration_s'])
   n=h.HealthMonitor(lambda:None,d,system=lambda:{});self.assertEqual(len(n.events),3)
 def test_rotation(self):
  with tempfile.TemporaryDirectory() as d:
   m=h.HealthMonitor(lambda:None,d,system=lambda:{});p=Path(d)/'health-events.jsonl';p.write_bytes(b'x'*262145)
   m.event('camera','故障',time.time());self.assertTrue((Path(d)/'health-events.1.jsonl').exists());self.assertLess(p.stat().st_size,1024)
 def test_snapshot_failure_sanitized(self):
  def fail():raise RuntimeError('password=SECRET')
  with tempfile.TemporaryDirectory() as d:
   x=h.HealthMonitor(fail,d,system=lambda:{}).sample();self.assertEqual(x['state'],'故障');self.assertNotIn('SECRET',json.dumps(x))
if __name__=='__main__':unittest.main()

class RateTest(unittest.TestCase):
 def test_global_budget_does_not_track_clients(self):
  with tempfile.TemporaryDirectory() as d:
   m=h.HealthMonitor(lambda:({},0,{}),Path(d),system=lambda:{})
   self.assertTrue(all(m.allow_read(now=1) for _ in range(20)))
   self.assertFalse(m.allow_read(now=1.1));self.assertTrue(m.allow_read(now=3))
