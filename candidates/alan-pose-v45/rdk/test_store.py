import os
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from store import Store,SCHEMA


class StoreRecoveryTests(unittest.TestCase):
    def test_additive_v45_migration_and_snapshot_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'old.sqlite'
            with closing(sqlite3.connect(path)) as db:
                db.executescript(SCHEMA)
                db.execute("INSERT INTO profiles(id,name,created) VALUES(7,'保留档案',1)")
                db.execute("INSERT INTO appearances(profile_id,feature,extractor) VALUES(7,'[1]','legacy')")
                db.execute("INSERT INTO action_feedback(label,features,created) VALUES('旧动作','[[1]]',1)")
                db.commit()
            s=Store(path)
            self.assertEqual(s.rows('SELECT id FROM profiles')[0][0],7)
            self.assertEqual(s.rows('SELECT provenance FROM appearances')[0][0],'v45')
            self.assertEqual(s.rows('SELECT frames FROM action_feedback')[0][0],'[]')
            s.backup(Path(tmp)/'backup')
            with self.assertRaises(FileExistsError):s.backup(Path(tmp)/'backup')
            restored=Path(tmp)/'restored'
            Store.restore_copy(Path(tmp)/'backup',restored)
            self.assertEqual(os.stat(restored).st_mode&0o777,0o600)
            copy=Store(restored)
            self.assertEqual(copy.rows('SELECT name FROM profiles')[0][0],'保留档案')
            self.assertEqual(copy.rows('PRAGMA integrity_check')[0][0],'ok')
            self.assertEqual(copy.rows('PRAGMA foreign_key_check'),[])
            copy.close();s.close()
    def test_corrupt_restore_never_replaces_existing_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'bad';source.write_bytes(b'not sqlite')
            target=Path(tmp)/'restored'
            with self.assertRaises(sqlite3.DatabaseError):Store.restore_copy(source,target)
            self.assertFalse(target.exists())
            target.write_bytes(b'keep')
            with self.assertRaises(FileExistsError):Store.restore_copy(source,target)
            self.assertEqual(target.read_bytes(),b'keep')
