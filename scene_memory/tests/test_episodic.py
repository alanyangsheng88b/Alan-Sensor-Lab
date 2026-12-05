import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from scene_memory.episodic import Engine, Store
from scene_memory.evaluate import score


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'memory.sqlite3'
        self.store=Store(self.path);self.e=Engine(self.store);self.t=100.;self.f=0

    def tearDown(self):
        self.store.close();self.temp.cleanup()

    def add(self,n=0,**kw):
        self.t+=.5;self.f+=1
        ds=[dict(name='body',score=0.,score_valid=False,bbox=[10+i*50,10,40+i*50,200],track_id=i) for i in range(n)]
        s=dict(ts=1700000000+self.t,mono=self.t,frame=self.f,session='a',model='tros-body',detections=ds,valid=True)
        s.update(kw)
        return self.e.ingest(s)

    def hold(self,n,k):
        return [self.add(n) for _ in range(k)]

    def kinds(self):
        return [r[0] for r in self.store.db.execute('SELECT type FROM events ORDER BY start')]

    def test_initial_person_is_observed_not_entered(self):
        self.hold(1,5);self.assertEqual(self.kinds(),['presence_observed'])

    def test_enter_leave_and_evidence(self):
        self.hold(0,8);self.hold(1,8);self.hold(0,8)
        self.assertEqual(self.kinds(),['empty_observed','presence_enter','presence_leave'])
        for row in self.store.db.execute('SELECT id FROM events'):
            e=self.store.event(row[0]);self.assertGreaterEqual(len(e['evidence']),2)
            self.assertIsNone(e['confidence'])
        self.assertEqual(self.store.integrity()['integrity'],['ok'])

    def test_single_false_positive_and_brief_occlusion(self):
        self.hold(0,8);self.add(1);self.hold(0,8)
        self.assertEqual(self.kinds(),['empty_observed'])
        self.hold(1,8);self.hold(0,3);self.hold(1,8)
        self.assertNotIn('presence_leave',self.kinds())

    def test_fault_is_unknown_and_recovery_not_enter(self):
        self.hold(0,8);r=self.add(valid=False,reason='camera_disconnected')
        self.assertEqual(r['state'],'unknown');self.hold(1,8)
        self.assertNotIn('presence_enter',self.kinds())

    def test_gap_restart_model_clock_and_duplicate(self):
        self.hold(0,8);self.t+=4;self.hold(1,6)
        self.assertNotIn('presence_enter',self.kinds())
        r=self.add(frame=1);self.assertEqual(r['state'],'unknown')
        self.hold(1,6);self.add(ts=1600000000);self.assertEqual(self.e.state,'unknown')
        self.hold(0,8);self.add(session='new',frame=1);self.assertEqual(self.e.state,'unknown')

    def test_multipeople_not_individual_entry(self):
        self.hold(1,6);self.hold(2,6)
        self.assertEqual(self.kinds(),['presence_observed','occupancy_changed'])

    def test_dwell_emits_once(self):
        self.hold(1,50);self.assertEqual(self.kinds().count('dwell'),1)

    def test_sqlite_reopen_does_not_invent_entry(self):
        self.hold(1,8);before=self.store.db.execute('SELECT COUNT(*) FROM events').fetchone()[0]
        self.store.close();self.store=Store(self.path);self.e=Engine(self.store)
        self.assertEqual(self.e.state,'unknown')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM events').fetchone()[0],before)

    def test_backup_fk_and_retention_preserve_evidence(self):
        self.hold(1,25);copy=Path(self.temp.name)/'backup.sqlite3';self.store.backup(copy)
        c=sqlite3.connect(copy);self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok');c.close()
        with self.assertRaises(FileExistsError):self.store.backup(copy)
        self.store.prune(1700000000+self.t-1)
        self.assertEqual(self.store.integrity()['foreign_keys'],[])
        for row in self.store.db.execute('SELECT id FROM events'):
            self.assertTrue(self.store.event(row[0])['evidence'])

    def test_retraction_query_unknown_and_audit(self):
        self.hold(1,5);eid=self.store.db.execute('SELECT id FROM events').fetchone()[0]
        self.assertEqual(self.store.presence(1700000000,1800000000)['status'],'supported')
        self.store.correct(eid,'human','false positive')
        self.assertEqual(self.store.presence(1700000000,1800000000)['status'],'unknown')
        self.assertEqual(len(self.store.event(eid)['revisions']),1)
        self.assertEqual(self.store.query(1700000000,1800000000)['events'],[])
        self.assertEqual(self.store.semantic(1700000000,1800000000)['reliable_fact'],None)

    def test_empty_does_not_prove_continuous_absence(self):
        self.hold(0,10)
        self.assertEqual(self.store.presence(1700000000,1800000000)['status'],'unknown')

    def test_unknown_confidence_allowed_only_native_tros(self):
        self.assertEqual(self.add(1,model='yolov5')['state'],'unknown')
        self.assertEqual(self.store.db.execute('SELECT valid FROM observations').fetchone()[0],0)

    def test_roi_and_low_scores(self):
        self.e=Engine(self.store,roi=(100,100,200,250))
        self.hold(1,8);self.assertEqual(self.e.state,'empty')

    def test_capacity_fails_closed(self):
        self.store.max_bytes=1
        with self.assertRaises(RuntimeError):self.add()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM observations').fetchone()[0],0)

    def test_matching_raw_counts_and_wrong_times(self):
        truth=[dict(type='presence_enter',ts=10),dict(type='presence_leave',ts=20)]
        pred=[dict(type='presence_enter',start=11,confirmed=12),dict(type='presence_leave',start=27,confirmed=30)]
        r=score(truth,pred);self.assertEqual((r['tp'],r['fp'],r['fn']),(1,1,1))
        self.assertEqual(r['precision'],.5);self.assertEqual(r['recall'],.5)

if __name__=='__main__':unittest.main()
