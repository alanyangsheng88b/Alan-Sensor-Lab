import importlib.util,unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import live_bridge as m
class Counts(unittest.TestCase):
 def test_yolo_two(self):
  self.assertEqual(m.normalize({'model':'yolov5','frames':2,'detections':[{'name':'person'},{'name':'person'},{'name':'chair'}]})['people'],2)
 def test_tros_sessions(self):
  self.assertEqual(m.normalize({'model':'tros-body','frames':3,'detections':[{'name':'body'},{'name':'head'},{'name':'hand'}]}, {'model':'tros-body','active':True,'stale':False,'count':2,'people':[{'dwell_seconds':4},{'dwell_seconds':6}]})['people'],2)
 def test_stale_rejected(self):
  with self.assertRaises(ValueError):m.normalize({'model':'tros-body','frames':3},{'active':True,'model':'tros-body','stale':True})
 def test_zero(self):
  self.assertEqual(m.normalize({'model':'yolov8','frames':4,'detections':[]})['people'],0)
if __name__=='__main__':unittest.main(verbosity=2)
