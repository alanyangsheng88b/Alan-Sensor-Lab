import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from camera_capture import capture_frames
class Stop:
 def is_set(self):return False
 def wait(self,n):pass
class Cap:
 def __init__(self,rows):self.rows=iter(rows);self.released=False
 def isOpened(self):return True
 def read(self):return next(self.rows,(False,None))
 def release(self):self.released=True
class CameraTest(unittest.TestCase):
 def test_disconnect_reconnect_without_duplicate_camera(self):
  first=Cap([(False,None)]*3);second=Cap([(True,'fresh')]);caps=iter([first,second]);events=[]
  def factory():
   c=next(caps)
   if c is second:self.assertTrue(first.released)
   return c
  gen=capture_frames(factory,Stop(),events.append,clock=lambda:1)
  self.assertEqual(next(gen),('fresh',1));gen.close();self.assertTrue(second.released);self.assertIn('camera_reopening',events)
 def test_no_infinite_reopen(self):
  opened=[]
  def factory():
   c=Cap([]);opened.append(c);return c
  with self.assertRaisesRegex(RuntimeError,'camera_reconnect_limit'):next(capture_frames(factory,Stop(),lambda x:None))
  self.assertEqual(len(opened),4);self.assertTrue(all(c.released for c in opened))
