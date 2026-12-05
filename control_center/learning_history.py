"""Bounded read-only view of ESP/RDK learning history; no images or embeddings."""
import json
import sqlite3
from pathlib import Path

DATABASE='/home/sunrise/digua-pose-v46/data/candidate.sqlite3'

def read_history(path=DATABASE):
 uri=Path(path).resolve().as_uri()+'?mode=ro'
 with sqlite3.connect(uri,uri=True,timeout=3) as db:
  db.row_factory=sqlite3.Row
  db.execute('PRAGMA query_only=ON')
  db.execute('BEGIN')
  people=[dict(r) for r in db.execute('''SELECT p.id,p.name,p.created,
   (SELECT COUNT(*) FROM appearances a WHERE a.profile_id=p.id) AS appearance_count
   FROM profiles p ORDER BY p.id DESC LIMIT 128''')]
  samples=[dict(r) for r in db.execute('''SELECT id,label,quality,created,model_version,valid
   FROM action_samples ORDER BY id DESC LIMIT 200''')]
  versions=[dict(r) for r in db.execute('SELECT id,created,reason FROM action_versions ORDER BY id DESC LIMIT 50')]
  counts={t:db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in ('profiles','action_samples','action_versions')}
  return {'source':'RDK V4.6 SQLite / ESP32 保存记录','people':people,'samples':samples,'versions':versions,'counts':counts,
          'limits':{'people':128,'samples':200,'versions':50},'recognition_accuracy':'unverified'}

if __name__=='__main__':
 print(json.dumps(read_history(),ensure_ascii=False))
