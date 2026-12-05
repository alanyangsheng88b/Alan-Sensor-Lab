import sqlite3,tempfile,unittest
from pathlib import Path
from learning_history import read_history

class History(unittest.TestCase):
 def test_reads_persisted_names_and_versions_without_private_features(self):
  with tempfile.TemporaryDirectory() as root:
   p=Path(root)/'data.sqlite3'
   with sqlite3.connect(p) as db:
    db.executescript('''CREATE TABLE profiles(id,name,created); CREATE TABLE appearances(profile_id,feature);
     CREATE TABLE action_samples(id,label,quality,created,model_version,valid);
     CREATE TABLE action_versions(id,created,reason);
     INSERT INTO profiles VALUES(1,'测试人物',100);
     INSERT INTO appearances VALUES(1,'private-embedding');
     INSERT INTO action_samples VALUES(2,'挥手',.9,200,'native59',1);
     INSERT INTO action_versions VALUES(3,200,'add sample');''')
   before=p.read_bytes();data=read_history(p)
   self.assertEqual(data['people'][0]['name'],'测试人物')
   self.assertEqual(data['people'][0]['appearance_count'],1)
   self.assertEqual(data['samples'][0]['label'],'挥手')
   self.assertEqual(data['versions'][0]['id'],3)
   self.assertNotIn('private-embedding',str(data))
   self.assertEqual(before,p.read_bytes())
 def test_missing_database_does_not_create_empty_history(self):
  with tempfile.TemporaryDirectory() as root:
   p=Path(root)/'missing.sqlite3'
   with self.assertRaises(sqlite3.OperationalError):read_history(p)
   self.assertFalse(p.exists())
