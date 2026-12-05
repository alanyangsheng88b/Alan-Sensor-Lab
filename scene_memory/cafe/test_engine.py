import json
from pathlib import Path
import tempfile
import unittest
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from episodic import Store
from cafe.engine import Engine,VehicleTracker
from cafe.storage import Ledger


class Rules(unittest.TestCase):
    def setUp(self):self.e=Engine();self.ts=100.;self.frame=0;self.events=[]
    def add(self,x=100,kind='person',keypoints=None,objects=None,ambiguous=False,dt=.25,**extra):
        self.ts+=dt;self.frame+=1
        p=dict(id=1,kind=kind,bbox=[x-20,40,x+20,440],score=.9 if kind!='person' else None,ambiguous=ambiguous)
        if keypoints:p.update(keypoints=keypoints,keypoint_confidence=[.9]*17)
        s=dict(ts=self.ts,mono=self.ts,session='source',frame_ref=str(self.frame),model_version='test-model',targets=[p],objects=objects or [],valid=True)
        s.update(extra);out=self.e.update(s);self.events.extend(out);return out
    def test_pass_requires_two_gates_and_time(self):
        for x in [80,150,220,300,380,460,520]:self.add(x)
        self.assertEqual([e['type'] for e in self.events],['pedestrian_pass'])
        self.assertEqual(self.events[0]['metadata']['direction'],'positive')
    def test_motion_origin_excludes_long_prior_standing(self):
        for _ in range(100):self.add(100)
        before=self.ts
        for x in [150,220,280,220,150,110]:self.add(x)
        event=[x for x in self.events if x['type']=='pedestrian_return'][0]
        self.assertGreaterEqual(event['start'],before-.5)
    def test_partial_path_not_pass(self):
        for x in [220,300,380,460,520]:self.add(x)
        self.assertEqual(self.events,[])
    def test_turnback_and_jitter(self):
        for x in [100,150,220,280,220,150,110]:self.add(x)
        self.assertIn('pedestrian_return',[e['type'] for e in self.events])
        self.setUp()
        for x in [100,103,99,110,100,98]*4:self.add(x)
        self.assertNotIn('pedestrian_return',[e['type'] for e in self.events])
    def test_stay_not_just_visible_duration(self):
        for _ in range(40):self.add(100)
        self.assertEqual([e['type'] for e in self.events].count('pedestrian_stay'),1)
        self.setUp()
        for x in range(100,500,10):self.add(x)
        self.assertNotIn('pedestrian_stay',[e['type'] for e in self.events])
    def test_no_bridging_across_fault_gap_or_crossing(self):
        for x in [80,150,220]:self.add(x)
        self.add(300,ambiguous=True)
        for x in [380,460,520]:self.add(x)
        self.assertNotIn('pedestrian_pass',[e['type'] for e in self.events])
        self.setUp()
        for x in [80,150,220]:self.add(x)
        self.add(300,valid=False)
        for x in [380,460,520]:self.add(x)
        self.assertNotIn('pedestrian_pass',[e['type'] for e in self.events])
    def test_clock_rollback_resets(self):
        self.add();self.add(ts=1)
        self.assertLessEqual(len(self.e.tracks),1);self.assertEqual(self.events,[])
    def test_buffers_bounded(self):
        for _ in range(500):self.add()
        self.assertTrue(all(len(t['points'])<=120 for t in self.e.tracks.values()))
    def test_vehicle_stop_and_direction(self):
        for _ in range(20):self.add(kind='car')
        self.assertNotIn('vehicle_stop',[e['type'] for e in self.events])
        self.setUp()
        for x in [100,115,135,150]:self.add(x,kind='car')
        for _ in range(20):self.add(150,kind='car')
        self.add(180,kind='car')
        self.assertIn('vehicle_stop',[e['type'] for e in self.events])
        self.setUp()
        for x in [540,480,400,320,240,160,100]:self.add(x,kind='car')
        self.assertEqual(self.events[0]['type'],'vehicle_pass')
        self.assertEqual(self.events[0]['metadata']['direction'],'negative')
    def test_long_vehicle_wait_is_not_short_stop_after_buffer_rolls(self):
        for x in [100,115,135,150]:self.add(x,kind='car')
        for _ in range(160):self.add(150,kind='car')
        self.add(180,kind='car')
        self.assertNotIn('vehicle_stop',[e['type'] for e in self.events])
    def cycle(self,label='cup'):
        # Head proxy (100,80); object stays near wrist. Far baseline -> near -> far.
        for y in [300,300,100,100,100,100,300]:
            pts=[[100,80] for _ in range(17)];pts[9]=[100,y];pts[10]=[150,300]
            obj=dict(name=label,bbox=[90,y-10,110,y+10],score=.9,ts=self.ts+.25,frame_ref='object'+str(self.frame),person_id=1)
            self.add(keypoints=pts,objects=[obj])
    def test_drink_is_cycle_candidate_not_confirmed_consumption(self):
        self.cycle();events=[e for e in self.events if e['type']=='drink_candidate']
        self.assertEqual(len(events),1);self.assertEqual(events[0]['certainty'],'action_candidate')
        self.assertFalse(events[0]['physical_action_confirmed'])
        self.assertTrue(events[0]['evidence'][-1]['strict_same_frame'] is False)
    def test_food_requires_two_cycles(self):
        self.cycle('sandwich');self.assertNotIn('eat_candidate',[e['type'] for e in self.events])
        self.cycle('sandwich');self.assertIn('eat_candidate',[e['type'] for e in self.events])
    def test_hand_head_without_object_is_not_eating(self):
        for _ in range(20):self.add(keypoints=[[100,80]]*17)
        self.assertNotIn('eat_candidate',[e['type'] for e in self.events])
    def test_iou_tracker_ambiguity_not_identity_claim(self):
        tracker=VehicleTracker()
        ds=[dict(name='car',bbox=[0,0,100,100],score=.9)]
        a=tracker.update(ds,1);b=tracker.update(ds,1.5);self.assertEqual(a[0]['id'],b[0]['id'])
        self.assertEqual(tracker.update(ds+[dict(name='car',bbox=[1,1,101,101],score=.9)],1.75),[])


class Storage(unittest.TestCase):
    def test_reuses_v1_schema_sparse_evidence_and_candidate_queries(self):
        with tempfile.TemporaryDirectory() as temp:
            store=Store(Path(temp)/'memory.sqlite3');ledger=Ledger(store)
            before=store.db.execute("SELECT sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
            r=Rules();r.setUp();r.cycle();event=[e for e in r.events if e['type']=='drink_candidate'][0]
            eid=ledger.put(event);self.assertIsNotNone(eid);self.assertIsNone(ledger.put(event))
            q=ledger.query(0,1000);self.assertEqual(q['events'][0]['status'],'candidate')
            self.assertEqual(store.db.execute('SELECT COUNT(*) FROM observations').fetchone()[0],3)
            self.assertEqual(store.query(0,1000,scene='cafe')['events'],[])
            store.correct(eid,'human','wrong association')
            self.assertEqual(ledger.query(0,1000)['status'],'unknown')
            self.assertEqual(ledger.aggregate(0,1000)['event_counts'],[])
            self.assertEqual(before,store.db.execute("SELECT sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall())
            self.assertEqual(store.integrity()['foreign_keys'],[]);store.close()

if __name__=='__main__':unittest.main()
