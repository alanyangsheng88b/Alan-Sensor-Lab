import sys,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE));sys.path.insert(0,str(HERE.parent/'voice'))
from probe import FrameRing
class RingTests(unittest.TestCase):
 def test_expiry(self):
  r=FrameRing();r.add(0,b'a',{'sha256':'hash'});r.add(9,b'b',{})
  self.assertEqual(r.summary(10)['frame_count'],1)
  self.assertFalse(r.summary(10)['image_exported'])
 def test_byte_bound(self):
  r=FrameRing(max_bytes=4);r.add(0,b'abc',{});r.add(1,b'def',{})
  self.assertEqual(r.summary(1)['bytes_in_ram'],3)
 def test_count_bound(self):
  r=FrameRing(max_frames=2)
  for t in range(5):r.add(t,b'x',{})
  self.assertEqual(r.summary(5)['frame_count'],2)
 def test_summary_never_contains_image_bytes(self):
  r=FrameRing();r.add(0,b'private-image',{'source':'loopback'})
  self.assertNotIn('private-image',str(r.summary(0)))
if __name__=='__main__':unittest.main()
