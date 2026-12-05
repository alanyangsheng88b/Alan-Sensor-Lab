"""RDK demo verification; metadata only, no recording, no YOLO service changes."""
import json
from pathlib import Path
from remote import ROOT, ssh


def main():
    deployment=json.loads((ROOT/'validation/2026-10-26-long-term-memory/deployment.json').read_text())
    release=deployment['release']
    code='import sys\nsys.path.insert(0,'+repr(release)+')\n'+r'''
import json,pathlib,subprocess,time
from episodic import Store
root=pathlib.Path.home()/'digua-scene-memory';db=root/'data/memory.sqlite3'
s=Store(db)
before={r[0] for r in s.db.execute('SELECT id FROM observations')}
events_before={r[0] for r in s.db.execute('SELECT id FROM events')}
s.close()
control=str(pathlib.Path(sys.path[0])/'control.py')
def ctl(action):
 r=subprocess.run([sys.executable,'-B',control,action],capture_output=True,text=True,timeout=15)
 if r.returncode:raise RuntimeError(r.stderr)
 return json.loads(r.stdout)
stopped=ctl('stop');started=ctl('start')
time.sleep(6)
s=Store(db)
after={r[0] for r in s.db.execute('SELECT id FROM observations')}
events_after={r[0] for r in s.db.execute('SELECT id FROM events')}
backup=root/'data'/('backup-'+str(time.time_ns())+'.sqlite3')
s.backup(backup)
b=Store(backup)
integrity=s.integrity();backup_integrity=b.integrity()
latest=s.db.execute('SELECT id FROM events ORDER BY start DESC LIMIT 1').fetchone()
correction=None
if latest:
 eid=latest[0];b.correct(eid,'automated-demo-on-backup-only','演示副本撤销，不评价或更改真实事件')
 correction=dict(event_id=eid,copy_status=b.event(eid)['status'],live_status=s.event(eid)['status'],copy_revision_count=len(b.event(eid)['revisions']))
latest_obs=[dict(r) for r in s.db.execute('SELECT id,ts,model,count,valid,reason FROM observations ORDER BY ts DESC LIMIT 3')]
state=json.loads((root/'collector-process.json').read_text());pid=state['pid']
proc_status=pathlib.Path('/proc/'+str(pid)+'/status').read_text()
proc_stat=pathlib.Path('/proc/'+str(pid)+'/stat').read_text()
video_files=[str(p) for pattern in ('*.jpg','*.mjpeg','*.mp4','*.avi') for p in root.rglob(pattern)]
result=dict(unix=time.time(),observations_before=len(before),observations_after=len(after),lost_observation_ids=sorted(before-after),
 events_before=len(events_before),events_after=len(events_after),lost_event_ids=sorted(events_before-events_after),
 stop=stopped,restart=started,status=ctl('status'),integrity=integrity,backup=str(backup),backup_integrity=backup_integrity,
 correction_on_copy=correction,latest_observations=latest_obs,collector_process_status=proc_status,collector_process_stat=proc_stat,
 video_files=video_files,
 events=[s.event(r[0]) for r in s.db.execute('SELECT id FROM events ORDER BY start')])
b.close();s.close()
print(json.dumps(result,ensure_ascii=False))
'''
    data=json.loads(ssh(code,timeout=45))
    path=ROOT/'validation/2026-10-26-long-term-memory/rdk-demo.json'
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:data[k] for k in ('observations_before','observations_after','lost_observation_ids','lost_event_ids','integrity','backup_integrity','correction_on_copy','video_files')},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
