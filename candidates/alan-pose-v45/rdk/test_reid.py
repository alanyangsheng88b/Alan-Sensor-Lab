"""Algorithm and safety fixtures only; not a real identity accuracy measurement."""
import json
import tempfile
import unittest
from pathlib import Path
import numpy as np
from store import Store
from reid import AppearanceReID


def crop(offset=0, height=96):
    a=np.full((height,48,3),[40+offset,70+offset,160+offset],dtype=np.uint8)
    a[::3,::2]//=2
    return a


class ReIDSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'db')
        self.r=AppearanceReID(self.store)
    def tearDown(self): self.store.close();self.tmp.cleanup()
    def enroll(self):
        for t in (0,.5,1): self.r.observe(1,crop(),t)
        return self.r.name(1,'艾岚',now=1)['profile_id']
    def test_quality_and_capture_span_and_freshness(self):
        for t in (0,.01,.02):self.r.observe(1,crop(),t)
        self.assertEqual(self.r.enrollment_status(1)['status'],'collecting')
        self.r.observe(1,crop(),.5)
        self.assertEqual(self.r.enrollment_status(1,now=.6)['status'],'ready')
        self.assertFalse(self.r.enrollment_status(1,now=9)['fresh'])
        with self.assertRaises(ValueError):self.r.name(1,'名字',now=9)
        out=self.r.observe(2,np.zeros((96,48,3),dtype=np.uint8),2)
        self.assertEqual(out['status'],'poor_crop_quality')
        self.assertEqual(self.r.enrollment_status(2)['observations'],0)
    def test_reused_track_does_not_inherit_profile_or_samples(self):
        self.enroll();self.r.observe(1,crop(),9)
        self.assertIsNone(self.r.tracks['1']['profile_id'])
        self.assertEqual(len(self.r.tracks['1']['features']),1)
        with self.assertRaises(ValueError): self.r.name(1,'别人',now=9)
    def test_reject_preserves_profile_and_blocks_contamination(self):
        pid=self.enroll()
        self.r.reject(1)
        before=len(self.store.rows('SELECT id FROM appearances'))
        for i in range(30): self.r.observe(1,crop(),2+i*.5)
        self.assertEqual(len(self.store.rows('SELECT id FROM profiles')),1)
        self.assertEqual(len(self.store.rows('SELECT id FROM appearances')),before)
        self.assertIsNone(self.r.tracks['1']['profile_id'])
        self.assertGreater(len(self.store.rows('SELECT id FROM identity_feedback WHERE profile_id=?',(pid,))),0)
    def test_explicit_duplicate_merge_and_rename_collision(self):
        pid=self.enroll()
        with self.store.transaction() as db:
            other=db.execute('INSERT INTO profiles(name,created) VALUES(?,?)',('重复档案',3)).lastrowid
            db.execute('INSERT INTO identity_feedback(profile_id,feature,extractor,created) VALUES(?,?,?,?)',(other,'[1]','test',3))
        with self.assertRaises(ValueError):self.r.rename(other,'艾岚')
        with self.assertRaises(ValueError):self.r.merge(other,other)
        self.assertEqual(self.r.merge(other,pid)['status'],'merged')
        self.assertEqual(len(self.store.rows('SELECT id FROM profiles')),1)
        self.assertEqual(self.store.rows('SELECT profile_id FROM identity_feedback')[0][0],pid)
        self.assertEqual(self.store.rows('PRAGMA foreign_key_check'),[])
    def test_consistent_high_confidence_scale_diversity_and_limit(self):
        self.enroll()
        initial=len(self.store.rows('SELECT id FROM appearances'))
        # Different crop scale is measured metadata, not a claim of viewpoint accuracy.
        for i in range(9):self.r.observe(1,crop(height=160),2+i*.5)
        self.assertEqual(len(self.store.rows('SELECT id FROM appearances')),initial+1)
        for i in range(9):self.r.observe(1,crop(height=160),7+i*.5)
        self.assertEqual(len(self.store.rows('SELECT id FROM appearances')),initial+1)
        row=self.store.rows("SELECT provenance,metadata FROM appearances WHERE provenance='auto_consistent'")[0]
        self.assertEqual(json.loads(row['metadata'])['height'],160)
    def test_deleted_profile_id_not_reused(self):
        first=self.enroll();self.r.delete(first)
        for t in (2,2.5,3):self.r.observe(1,crop(),t)
        second=self.r.name(1,'新档案',now=3)['profile_id']
        self.assertGreater(second,first)

    def test_uncertain_matching_does_not_adapt(self):
        self.enroll()
        initial=len(self.store.rows('SELECT id FROM appearances'))
        with self.store.transaction() as db:
            pid=db.execute('INSERT INTO profiles(name,created) VALUES(?,?)',('相似人物',3)).lastrowid
            f=self.r.feature(crop())
            db.execute('INSERT INTO appearances(profile_id,feature,extractor) VALUES(?,?,?)',(pid,json.dumps(f.tolist()),self.r.extractor))
        for i in range(20):self.r.observe(1,crop(height=160),2+i*.5)
        self.assertIsNone(self.r.tracks['1']['profile_id'])
        self.assertEqual(len(self.store.rows('SELECT id FROM appearances')),initial+1)
