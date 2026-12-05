"""Temporal and negative data safety; fixture labels do not prove action semantics."""
import json
import tempfile
import unittest
from pathlib import Path
from store import Store
from actions import SceneActions
from test_learning import frame


class SceneHistoryTests(unittest.TestCase):
    def test_explicit_invalid_hand_keeps_raw_coordinate_and_unknown(self):
        from actions import clean_frame
        f=frame(1);f['people'][0]['left_hand'][0]=[1.03,-.02,None,False]
        f['people'][0]['left_hand'][1]=[.3,.4,None,True]
        p=clean_frame(f)['people'][0]
        self.assertEqual(p['left_hand'][0],[1.03,-.02,0.])
        self.assertFalse(p['left_hand_geometry_mask'][0]);self.assertFalse(p['left_hand_confidence_known'][0])
        self.assertTrue(p['left_hand_geometry_mask'][1]);self.assertFalse(p['left_hand_confidence_known'][1])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.s=Store(Path(self.tmp.name)/'db');self.a=SceneActions(self.s)
    def tearDown(self):self.s.close();self.tmp.cleanup()
    def test_recent_window_is_seconds_at_variable_hz_and_stall(self):
        for i in range(30): self.a.observe(frame(i*.7,count=2))
        recent=self.a.recent_frames()
        span=recent[-1]['timestamp']-recent[0]['timestamp']
        self.assertLessEqual(span,10);self.assertGreater(span,9)
        self.a.observe(frame(100))
        self.assertEqual(len(self.a.recent_frames()),1)
        self.assertEqual(self.a.reject('挥手')['status'],'insufficient_recent_scene')
    def test_negative_stores_full_body_hands_tracks_model_and_window(self):
        for i in range(60):self.a.observe(frame(i*.2,count=2))
        result=self.a.reject('集体挥手')
        self.assertEqual(result['status'],'rejected');self.assertTrue(result['full_window_observed'])
        row=self.s.rows('SELECT * FROM action_feedback')[0];fs=json.loads(row['frames'])
        self.assertGreaterEqual(row['duration'],9.5);self.assertEqual(row['model_version'],'test-v3')
        self.assertEqual(len(fs[-1]['people']),2)
        p=fs[-1]['people'][0]
        self.assertEqual(len(p['body']),17);self.assertEqual(len(p['left_hand']),21);self.assertEqual(len(p['right_hand']),21)
        self.assertEqual(p['track_id'],'1')
        self.assertIn('raw_hands',fs[-1])
    def test_slow_sampling_cannot_bypass_duration_limit(self):
        self.a.start('过长动作')
        for i in range(10):self.a.observe(frame(i*3))
        out=self.a.stop();self.assertEqual(out['status'],'rejected_quality');self.assertTrue(out['overflow'])
        self.assertEqual(len(self.a.active_samples()),0)
    def test_partial_window_does_not_claim_ten_seconds(self):
        for i in range(8):self.a.observe(frame(i*.4))
        result=self.a.reject('动作')
        self.assertFalse(result['full_window_observed']);self.assertLess(result['observed_span_seconds'],3)
