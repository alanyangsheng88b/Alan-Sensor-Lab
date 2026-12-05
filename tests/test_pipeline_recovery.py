"""Execute the real Pipeline process loop with hardware dependencies replaced."""
import ast,collections,logging,sys,tempfile,types,unittest
from pathlib import Path
from logging.handlers import RotatingFileHandler
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from tros_health import Recovery

class PipelineRecoveryTest(unittest.TestCase):
 def exercise(self,limit):
  class Clock:
   now=0
   @classmethod
   def monotonic(cls):cls.now+=31;return cls.now
   @classmethod
   def time(cls):return 1000+cls.now
  class Image:
   shape=(480,640,3)
   def copy(self):return self
   def tobytes(self):return b'jpeg'
  requested=[];failed=[0]
  class Session:
   def __init__(self,name):
    requested.append(name);self.name='tros-body' if len(requested)==1 else name;self.closed=False
    self.last_meta={'source_stamp':Clock.time(),'updated_at':Clock.time(),'persons':[],'hands':[]}
   def predict(self,img):
    if len(requested)==1 and failed[0]<limit:
     failed[0]+=1;raise RuntimeError('injected stale source')
    return [],1,1,img
   def close(self):self.closed=True
  class Stop:
   done=False
   def is_set(self):return self.done
   def set(self):self.done=True
  stop=Stop()
  class Condition:
   calls=0
   def __enter__(self):return self
   def __exit__(self,*args):pass
   def notify_all(self):pass
   def wait_for(self,*args,**kwargs):
    self.calls+=1;p.capture_id=self.calls
    if self.calls>7:stop.set()
    return True
  tree=ast.parse((Path(__file__).resolve().parents[1]/'scripts/yolo_stream.py').read_text())
  cls=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=='Pipeline')
  cv=types.SimpleNamespace(rectangle=lambda *a:None,putText=lambda *a:None,imencode=lambda *a:(True,Image()),IMWRITE_JPEG_QUALITY=1,FONT_HERSHEY_SIMPLEX=1)
  ns={'ModelSession':Session,'time':Clock,'deque':collections.deque,'Path':Path,'logging':logging,'RotatingFileHandler':RotatingFileHandler,'Recovery':Recovery,'cv2':cv,'json':__import__('json')}
  exec(compile(ast.Module(body=[cls],type_ignores=[]),'actual-Pipeline','exec'),ns)
  p=ns['Pipeline'].__new__(ns['Pipeline']);p.stop=stop;p.cv=Condition();p.frame=Image();p.capture_time=1;p.capture_id=0;p.rotation=0;p.requested_model='tros-body';p.model_name='tros-body';p.model_request_generation=0;p.model_error=None;p.samples=collections.deque();p.frames=0;p.error=None
  p.recovery_events=collections.deque();p.recovery_started={};p.recovery_logger=logging.getLogger('test-recovery')
  p.interaction=types.SimpleNamespace(reset=lambda *a:None,update=lambda *a:{'people':[]});p.interaction_meta={}
  with tempfile.TemporaryDirectory() as d:
   p.args=types.SimpleNamespace(output=d,quality=75);p.process()
  self.assertIsNone(p.error);self.assertEqual(failed[0],limit)
  self.assertEqual(p.requested_model,'tros-body');self.assertGreater(p.frames,1);self.assertIsNone(p.model_error)
  return requested
 def test_automatic_tros_recovery_stays_selected(self):
  self.assertEqual(self.exercise(3),['yolov5','yolov5','tros-body'])
 def test_transient_error_clears_wireless_rejection(self):
  self.assertEqual(self.exercise(1),['yolov5'])
