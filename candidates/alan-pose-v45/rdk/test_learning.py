"""Synthetic unit tests exercise algorithms; they are not camera/hardware acceptance."""
import tempfile
import unittest
from pathlib import Path
import numpy as np
from store import Store
from reid import AppearanceReID
from actions import SceneActions,clean_frame,sequence_features,distance


def frame(t, wave=False, tid=1, count=1, hands=True):
    people=[]
    for person in range(count):
        pts=[]
        for j in range(17):
            pts.append([.2+(j%3)*.1+person*.25,.1+(j//3)*.12,.95])
        if wave: pts[9]=[.15+.08*np.sin(t*3),.1,.95]
        hand=[[.3+i*.002,.2+i*.002,.9] for i in range(21)] if hands else [None]*21
        people.append({'track_id':tid+person,'body':pts,'left_hand':hand,'right_hand':hand})
    return {'timestamp':t,'people':people,'model_version':'test-v3'}

class LearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'test.sqlite';self.s=Store(self.path)
    def tearDown(self): self.s.close();self.tmp.cleanup()
    def image(self,color):
        a=np.full((48,32,3),color,dtype=np.uint8);a[::3,::2]=np.asarray(color)//2;return a
    def test_reid_image_unknown_multi_frame_cross_track_feedback_restart(self):
        r=AppearanceReID(self.s)
        red=self.image([20,30,220]);blue=self.image([230,30,20])
        for i in range(3): self.assertIsNone(r.observe(1,red,i)['profile_id'])
        p=r.name(1,"A');--")['profile_id']
        for i in range(2): self.assertEqual(r.observe(1,red,3+i)['profile_id'],p)
        self.assertEqual(r.observe(1,red,5)['profile_id'],p)
        for i in range(3): self.assertIsNone(r.observe(2,red,5+i*.1)['profile_id'])
        for i in range(3): self.assertIsNone(r.observe(8,blue,10+i)['profile_id'])
        for i in range(3): result=r.observe(9,red,20+i)
        self.assertEqual(result['profile_id'],p)
        r.name(9,'0');self.assertEqual(len(self.s.rows('SELECT * FROM profiles')),1)
        r=AppearanceReID(self.s)
        for i in range(4): self.assertIsNone(r.observe(10,red,30+i)['profile_id'])
        r.rename(p,'新名字');self.assertEqual(self.s.rows('SELECT name FROM profiles')[0]['name'],'新名字')
        r.delete(p);self.assertEqual(len(self.s.rows('SELECT * FROM profiles')),0)
    def test_outer_ledger_rollback_is_atomic(self):
        self.s.db.execute('SAVEPOINT control_request')
        with self.s.transaction() as db:
            db.execute('INSERT INTO profiles(name,created) VALUES(?,?)',('Alan',1))
        self.s.db.execute('ROLLBACK TO SAVEPOINT control_request')
        self.s.db.execute('RELEASE SAVEPOINT control_request')
        self.assertEqual(len(self.s.rows('SELECT * FROM profiles')),0)

    def test_raw_hands_retained(self):
        f=frame(1)
        f['raw_hands']=[{'hand_id':7,'keypoints':[[642.,200.]]+[[100.,200.]]*20,'keypoint_confidence':[]}]
        c=clean_frame(f)
        self.assertEqual(c['raw_hands'][0]['keypoints'][0],[642.,200.])
        self.assertFalse(c['raw_hands'][0]['valid_mask'][0])
        self.assertEqual(c['raw_hands_coordinate_space']['width'],640)
        self.assertEqual(len(sequence_features([c])[0]),369)

    def test_unknown_confidence_and_empty_hands(self):
        f=frame(1);f['people'][0]['left_hand']=[]
        f['people'][0]['right_hand']=[[.4,.3,None]]*21
        c=clean_frame(f);p=c['people'][0]
        self.assertEqual(len(p['left_hand']),21)
        self.assertEqual(p['right_hand'][0],[.4,.3,0.])
        self.assertFalse(p['right_hand_mask'][0]);self.assertFalse(p['right_hand_confidence_known'][0])
        self.assertTrue(p['right_hand_geometry_mask'][0])
        self.assertTrue(np.isfinite(sequence_features([c])).all())

    def test_enroll_then_immediate_zero_and_duplicate(self):
        r=AppearanceReID(self.s);im=self.image([20,50,200])
        for i in range(3):r.observe(1,im,i)
        pid=r.name(1,'Alan')['profile_id']
        self.assertGreater(self.s.rows('SELECT created FROM profiles WHERE id=?',(pid,))[0]['created'],1_000_000_000)
        self.assertEqual(r.reject(1)['profile_id'],pid)
        self.assertEqual(len(self.s.rows('SELECT * FROM profiles')),1)
        for i in range(3):r.observe(2,im,10+i)
        with self.assertRaises(ValueError):r.name(2,'Clone')
        self.assertEqual(len(self.s.rows('SELECT * FROM profiles')),1)

    def test_overflow_scene_invalidates_entire_teaching(self):
        a=SceneActions(self.s);a.start('群体')
        for i in range(16):a.observe(frame(i*.2))
        with self.assertRaises(ValueError):a.observe(frame(4,count=17))
        self.assertEqual(a.stop()['status'],'rejected_quality')
        self.assertEqual(len(a.active_samples()),0)

    def test_invalid_inputs(self):
        r=AppearanceReID(self.s)
        with self.assertRaises(ValueError): r.observe(1,np.zeros((3,3,3)))
        f=frame(1);f['people'][0]['body'][0][0]=float('nan')
        with self.assertRaises(ValueError): clean_frame(f)
        f=frame(1);f['people'][0]['body']=[]
        with self.assertRaises(ValueError): clean_frame(f)
    def teach(self,a,t,label='挥手',wave=True,count=1):
        a.start(label)
        for i in range(16): a.observe(frame(t+i*.2,wave,1,count))
        return a.stop()
    def test_actions_quality_repetition_recognition_negative_rollback_restart(self):
        a=SceneActions(self.s)
        a.start('空')
        for i in range(16): a.observe({'timestamp':i*.2,'people':[]})
        self.assertEqual(a.stop()['status'],'rejected_quality')
        first=self.teach(a,10);self.assertEqual(first['status'],'needs_more_samples')
        for i in range(16): self.assertEqual(a.observe(frame(20+i*.2,True))['status'],'unknown')
        second=self.teach(a,30);self.assertEqual(second['status'],'ready')
        for i in range(21): result=a.observe(frame(40+i*.2,True,tid=99))
        self.assertEqual(result['label'],'挥手')
        self.assertEqual(a.reject()['status'],'rejected')
        for i in range(21): result=a.observe(frame(50+i*.2,True))
        self.assertEqual(result['status'],'unknown')
        # Pattern-specific suppression must not delete sample library.
        self.assertEqual(len(a.active_samples()),2)
        v=a.invalidate(second['sample_id'])['version'];self.assertEqual(len(a.active_samples()),1)
        a.rollback(second['version']);self.assertEqual(len(a.active_samples()),2)
        a=SceneActions(self.s);self.assertEqual(len(a.active_samples()),2)
        self.assertEqual(self.s.rows('PRAGMA integrity_check')[0][0],'ok')
        with self.assertRaises(ValueError): a.rollback(999999)
    def test_whole_scene_and_hands_and_id_invariance(self):
        fs=[clean_frame(frame(i*.2,True)) for i in range(16)]
        other=[clean_frame(frame(i*.2,True,tid=90)) for i in range(16)]
        self.assertAlmostEqual(distance(sequence_features(fs),sequence_features(other)),0)
        group=[clean_frame(frame(i*.2,True,count=2)) for i in range(16)]
        missing=[clean_frame(frame(i*.2,True,hands=False)) for i in range(16)]
        self.assertGreater(distance(sequence_features(fs),sequence_features(group)),.01)
        self.assertGreater(distance(sequence_features(fs),sequence_features(missing)),.01)
        self.assertTrue(all(not x for x in missing[0]['people'][0]['left_hand_mask']))
    def test_action_sample_resource_limit(self):
        a=SceneActions(self.s)
        first=self.teach(a,10)
        source=self.s.rows('SELECT * FROM action_samples')[0]
        with self.s.transaction() as db:
            for i in range(7):
                db.execute('INSERT INTO action_samples(label,frames,features,quality,created,model_version) VALUES(?,?,?,?,?,?)',
                           (source['label'],source['frames'],source['features'],source['quality'],source['created'],source['model_version']))
        self.assertEqual(self.teach(a,30)['status'],'rejected_resource_limit')
        self.assertEqual(len(a.active_samples()),8)

    def test_monotonic_and_bounded_learning(self):
        a=SceneActions(self.s,max_seconds=3);a.start('长')
        for i in range(25): a.observe(frame(i*.2))
        self.assertTrue(a.stop()['overflow']);self.assertLessEqual(len(a.ring),15)
        with self.assertRaises(ValueError): a.observe(frame(1))

if __name__=='__main__': unittest.main()
