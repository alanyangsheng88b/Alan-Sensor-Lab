"""Real process termination verifies committed SQLite records survive process death."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scene_memory.episodic import Store


class CrashTests(unittest.TestCase):
    def test_committed_records_survive_abrupt_process_exit(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'memory.sqlite3'
            code='''from scene_memory.episodic import Engine,Store
import os,sys
s=Store(sys.argv[1]);e=Engine(s)
for i in range(8):
 e.ingest(dict(ts=1700000000+i*.5,mono=100+i*.5,session='test',frame=i,model='tros-body',valid=True,detections=[]))
os._exit(23)
'''
            p=subprocess.run([sys.executable,'-c',code,str(path)],cwd=Path(__file__).resolve().parents[2])
            self.assertEqual(p.returncode,23)
            store=Store(path)
            try:
                self.assertEqual(store.db.execute('SELECT COUNT(*) FROM observations').fetchone()[0],8)
                self.assertEqual(store.db.execute('SELECT COUNT(*) FROM events').fetchone()[0],1)
                self.assertEqual(store.integrity()['integrity'],['ok'])
                self.assertEqual(store.integrity()['foreign_keys'],[])
            finally:store.close()
