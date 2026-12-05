import ast,json,tempfile,types,unittest
from pathlib import Path
class FreshnessTest(unittest.TestCase):
 def session(self,root,worker_exit=False):
  src=Path(__file__).resolve().parents[1]/'scripts/ai_models.py';cls=next(x for x in ast.parse(src.read_text()).body if isinstance(x,ast.ClassDef) and x.name=='ModelSession')
  class Clock:
   n=10
   @classmethod
   def monotonic(cls):cls.n+=.01;return cls.n
   @classmethod
   def time(cls):return -1000
   @classmethod
   def sleep(cls,n):cls.n+=n
  scope={'time':Clock,'json':json,'cv2':types.SimpleNamespace(imread=lambda x:'real-image-fixture')};exec(compile(ast.Module(body=[cls],type_ignores=[]),str(src),'exec'),scope)
  obj=scope['ModelSession'].__new__(scope['ModelSession']);obj.name='tros-body';obj.worker=types.SimpleNamespace(poll=lambda:1 if worker_exit else None);obj.worker_out=root;obj.worker_started=1000;obj.worker_started_monotonic=9;obj.last_worker_frame=-1
  return obj
 def test_monotonic_freshness_and_same_frame_hand_revision(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);meta={'published_monotonic':10,'updated_at':-1000,'frame_count':1,'source_revision':0,'detections':[],'inference_ms':1,'pipeline_ms':2};(p/'latest.json').write_text(json.dumps(meta));s=self.session(p)
   self.assertEqual(s.predict(None)[3],'real-image-fixture');self.assertEqual(s.last_worker_frame,(1,0))
   meta['source_revision']=1;(p/'latest.json').write_text(json.dumps(meta));s.predict(None);self.assertEqual(s.last_worker_frame,(1,1))
 def test_node_exit_is_distinct_from_timeout(self):
  with tempfile.TemporaryDirectory() as tmp:
   with self.assertRaisesRegex(RuntimeError,'bridge exited'):self.session(Path(tmp),worker_exit=True).predict(None)
