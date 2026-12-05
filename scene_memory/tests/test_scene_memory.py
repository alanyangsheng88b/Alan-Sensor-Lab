import importlib.util
import math
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location('scene_memory_core',Path(__file__).resolve().parents[1]/'memory.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class Tests(unittest.TestCase):
    def setUp(self):
        self.t=100.0
        self.mem=m.Memory(clock=lambda:self.t)
    def add(self,n,f=None,**kw):
        return self.mem.observe(n, f if f is not None else int(self.t*10),kw.get('model','tros-body'),kw.get('session','run-a'))
    def test_stats_and_change_event_not_individual_identity(self):
        self.add(2);self.t+=1;self.add(4);self.t+=1;self.add(1)
        s=self.mem.snapshot()
        self.assertEqual(s['observed_counts'],{'start':2,'end':1,'min':1,'max':4})
        self.assertEqual([e['delta'] for e in s['events']],[2,-3])
        self.assertTrue(all('not_individual' in e['meaning'] for e in s['events']))
    def test_no_sample_is_not_zero(self):
        s=self.mem.snapshot();self.assertIsNone(s['current_count']);self.assertIsNone(s['observed_counts'])
        self.add(0);self.assertEqual(self.mem.snapshot()['current_count'],0)
    def test_window_prunes_samples_and_events(self):
        self.add(1);self.t+=1;self.add(2);self.t+=10.01
        s=self.mem.snapshot();self.assertEqual(s['sample_count'],0);self.assertEqual(s['events'],[])
    def test_fault_and_stale_do_not_report_current_count(self):
        self.add(2);self.mem.mark_fault('camera_disconnected');s=self.mem.snapshot()
        self.assertIsNone(s['current_count']);self.assertEqual(s['observed_counts']['end'],2)
        self.t+=1;self.add(3);s=self.mem.snapshot();self.assertEqual(s['events'],[]);self.assertTrue(s['sampling_gaps'])
        self.t+=3;self.assertIsNone(self.mem.snapshot()['current_count'])
    def test_long_gap_does_not_infer_change(self):
        self.add(1);self.t+=4;self.add(4)
        self.assertEqual(self.mem.snapshot()['events'],[]);self.assertTrue(self.mem.snapshot()['sampling_gaps'])
    def test_source_change_resets_history(self):
        self.add(1);self.t+=1;self.add(2)
        self.t+=1;self.add(5,1,model='yolov5')
        s=self.mem.snapshot();self.assertEqual(s['sample_count'],1);self.assertEqual(s['events'],[])
        self.t+=1;self.add(4,0,model='yolov5',session='run-b')
        self.assertEqual(self.mem.snapshot()['sample_count'],1)
    def test_frozen_duplicate_and_backward_frame_rejected(self):
        self.add(1,8)
        for frame in (8,7):
            self.t+=.1
            with self.assertRaises(ValueError):self.add(2,frame)
            self.assertEqual(self.mem.snapshot()['fault'],'duplicate_or_frozen_source_frame')
        self.t+=1;self.add(3,9);self.assertEqual(self.mem.snapshot()['events'],[])
    def test_clock_rollback_clears_history(self):
        self.add(2);self.t-=1
        with self.assertRaises(ValueError):self.mem.snapshot()
        s=self.mem.snapshot();self.assertEqual(s['sample_count'],0);self.assertEqual(s['fault'],'monotonic_clock_rollback')
    def test_invalid_samples_do_not_mutate(self):
        self.add(1,1)
        for count in (True,1.5,-1,10000,math.nan):
            with self.assertRaises(ValueError):self.add(count,2)
        for f in (True,-1,'2',math.nan):
            with self.assertRaises(ValueError):self.add(2,f)
        self.assertEqual(self.mem.snapshot()['sample_count'],1)
    def test_bounded_samples_and_events(self):
        self.mem=m.Memory(clock=lambda:self.t,max_samples=3,max_events=2)
        for i in range(8):self.t+=.1;self.add(i,i)
        s=self.mem.snapshot();self.assertEqual(s['sample_count'],3);self.assertEqual(len(s['events']),2)
        self.assertTrue(s['sample_capacity_truncated']);self.assertTrue(s['event_capacity_truncated'])
    def test_wall_nan_and_clock_nan_rejected(self):
        with self.assertRaises(ValueError):self.mem.observe(1,1,'m','s',sampled_unix=math.nan)
        self.t=math.nan
        with self.assertRaises(ValueError):self.mem.snapshot()
    def test_coverage_does_not_imply_full_unobserved_window(self):
        self.add(1,1);self.assertFalse(self.mem.snapshot()['full_window_observed'])
        for i in range(1,10):self.t+=1;self.add(1,i+1)
        self.assertFalse(self.mem.snapshot()['full_window_observed'])
        self.assertTrue(self.mem.snapshot()['window_coverage_with_sampling_tolerance'])
        self.t+=1;self.add(1,11)
        self.assertTrue(self.mem.snapshot()['full_window_observed'])
    def test_event_start_outside_window_marked(self):
        self.add(1,1);self.t+=1;self.add(2,2);self.t+=9.5
        event=self.mem.snapshot()['events'][0]
        self.assertTrue(event['from_before_window'])

    def test_invalid_bounds(self):
        for kw in ({'window_s':math.nan},{'window_s':11},{'max_samples':1},{'max_events':0},{'max_gap_s':11}):
            with self.assertRaises(ValueError):m.Memory(**kw)

if __name__=='__main__':unittest.main()
