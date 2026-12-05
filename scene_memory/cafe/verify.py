"""Read-only preservation and regression verification, plus isolated storage workload."""
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
sys.path.insert(0,str(HERE.parent))
from remote import ssh


def main():
    plan=json.loads((PROJECT/'validation/2026-10-26-cafe-v2/deployment.json').read_text())
    code='import sys\nsys.path.insert(0,'+repr(plan['v1_release'])+')\n'+r'''
import hashlib,json,os,pathlib,sqlite3,time,urllib.request
from episodic import Store
root=pathlib.Path.home()/'digua-scene-memory';s=Store(root/'data/memory.sqlite3')
'''
    code+='snapshot=json.loads(pathlib.Path('+repr(plan['snapshot'])+').read_text())\n'
    code+=r'''
checks={}
for table,rows in snapshot.items():
 checked=0;lost=0;changed=0
 for r in rows:
  if table=='evidence':now=s.db.execute('SELECT * FROM evidence WHERE event_id=? AND observation_id=?',r['key']).fetchone()
  else:now=s.db.execute('SELECT * FROM '+table+' WHERE id=?',(r['key'],)).fetchone()
  checked+=1
  if now is None:lost+=1
  elif hashlib.sha256(json.dumps(tuple(now),ensure_ascii=False).encode()).hexdigest()!=r['sha256']:changed+=1
 checks[table]=dict(checked=checked,lost=lost,changed=changed)
responses={}
for path in ['/','/status','/raw.jpg','/snapshot.jpg','/interaction','/events?after=0','/comparison','/inventory','/interaction-report','/stream.mjpg']:
 try:
  with urllib.request.urlopen('http://127.0.0.1:8080'+path,timeout=3) as r:
   data=r.read(2048 if path=='/stream.mjpg' else 2097152);responses[path]=dict(http=r.status,bytes_read=len(data))
 except Exception as e:responses[path]=dict(error=str(e))
state=json.loads((root/'data/cafe-process.json').read_text());pid=state['pid']
source=pathlib.Path('/home/sunrise/digua-yolo-wireless/current').resolve()
row=s.db.execute("SELECT COUNT(*),COALESCE(SUM(length(payload)),0),MIN(ts),MAX(ts) FROM observations WHERE scene='full'").fetchone()
out=dict(unix=time.time(),preservation=checks,integrity=s.integrity(),web=responses,
 cafe_process=state,cafe_status=json.loads((root/'data/cafe-status.json').read_text()),
 cafe_proc_status=pathlib.Path('/proc/'+str(pid)+'/status').read_text(),
 cafe_proc_stat=pathlib.Path('/proc/'+str(pid)+'/stat').read_text(),
 v1_observations=dict(count=row[0],payload_bytes=row[1],first_ts=row[2],last_ts=row[3]),
 cafe_observations=dict(s.db.execute("SELECT 'count', COUNT(*) FROM observations WHERE scene='cafe'").fetchall()),
 existing_source_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in source.glob('*.py')},
 existing_v1_source_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in pathlib.Path(sys.path[0]).glob('*.py')},
 video_files=[str(p) for pattern in ('*.jpg','*.mp4','*.mjpeg','*.avi') for p in root.rglob(pattern)])
s.close();print('CAFE_JSON='+json.dumps(out))
'''
    output=ssh(code,timeout=40);data=json.JSONDecoder().raw_decode(output.split('CAFE_JSON=')[-1])[0]
    path=PROJECT/'validation/2026-10-26-cafe-v2/regression.json';path.write_text(json.dumps(data,indent=2)+'\n')
    print(json.dumps({k:data[k] for k in ('preservation','integrity','video_files')},indent=2))

if __name__=='__main__':main()
