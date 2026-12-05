import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from memory import SceneMemory
from analysis import analyze
class AnalysisTests(unittest.TestCase):
 def test_changes_are_not_claimed_as_entries(self):
  now=[0];m=SceneMemory(clock=lambda:now[0]);m.add(1,1,'yolo','test');now[0]=1;m.add(2,2,'yolo','test')
  a=analyze(m.snapshot());self.assertEqual(a['increase_observations'],1);self.assertIn('不等同于确认人员进出',a['summary'])
 def test_stale_never_claims_current_count(self):
  now=[0];m=SceneMemory(clock=lambda:now[0]);m.add(3,1,'yolo','test');now[0]=4
  a=analyze(m.snapshot());self.assertIsNone(a['current_count']);self.assertIn('不能把历史人数',a['summary'])
 def test_no_data_is_not_zero(self):
  a=analyze(SceneMemory().snapshot());self.assertIsNone(a['current_count']);self.assertIn('无法确认',a['summary'])
if __name__=='__main__':unittest.main()
