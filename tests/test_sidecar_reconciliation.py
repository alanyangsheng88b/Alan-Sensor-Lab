import importlib.util,sqlite3,unittest
from pathlib import Path
p=Path(__file__).resolve().parents[1]/'candidates/alan-pose-v45/reconcile_sidecars.py';spec=importlib.util.spec_from_file_location('reconcile',p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class ReconcileTest(unittest.TestCase):
 def make(self):
  d=sqlite3.connect(':memory:')
  for n in m.TABLES:d.execute('create table '+n+'(id integer primary key, value text)')
  d.execute('create table settings(key text primary key,value text)');return d
 def test_additive_schema_keeps_retained_data(self):
  a,b=self.make(),self.make();a.execute("insert into profiles values(1,'private')");b.execute("insert into profiles values(1,'private')");b.execute("alter table appearances add quality real default 1")
  try:self.assertTrue(all(x['common_columns_equal'] for x in m.compare(a,b).values()))
  finally:a.close();b.close()
 def test_divergence_never_overwrites(self):
  a,b=self.make(),self.make();b.execute("insert into profiles values(1,'private')")
  try:self.assertFalse(m.compare(a,b)['profiles']['common_columns_equal']);self.assertEqual(b.execute('select count(*) from profiles').fetchone()[0],1)
  finally:a.close();b.close()
