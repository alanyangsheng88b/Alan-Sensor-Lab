"""Explicit immutable V2 deployment, sharing the V1 database and storage code."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shlex
import sys

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
sys.path.insert(0,str(HERE.parent))
from remote import ssh
FILES=('engine.py','storage.py','runner.py','control.py','config.json')
REPORT=PROJECT/'validation/2026-10-26-cafe-v2/deployment.json'


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='cmd',required=True)
    for verb in ('plan','install','start','stop','status'):sub.add_parser(verb)
    r=sub.add_parser('run');r.add_argument('args',nargs=argparse.REMAINDER)
    a=p.parse_args()
    v1=json.loads((PROJECT/'validation/2026-10-26-long-term-memory/deployment.json').read_text())
    data={n:base64.b64encode((HERE/n).read_bytes()).decode() for n in FILES}
    data['dependencies.json']=base64.b64encode(json.dumps(dict(v1_release=v1['release'])).encode()).decode()
    digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    release='/home/sunrise/digua-scene-memory/releases/cafe-v2-'+digest[:16]
    plan=dict(release=release,v1_release=v1['release'],database=v1['database'],schema_changes=0,recording=False,
        files={k:hashlib.sha256(base64.b64decode(v)).hexdigest() for k,v in data.items()})
    if a.cmd=='plan':print(json.dumps(plan,indent=2));return
    sys.path.insert(0,str(PROJECT/'scripts'))
    from runtime import ensure_ssh
    ensure_ssh()
    if a.cmd=='install':
        code='import base64,hashlib,json,os,pathlib,sys,time\nos.umask(0o077)\n'
        code+='sys.path.insert(0,'+repr(v1['release'])+')\nfrom episodic import Store\n'
        code+='db=Store('+repr(v1['database'])+')\n'
        code+='backup=pathlib.Path('+repr(v1['database'])+').parent/("before-cafe-v2-"+str(time.time_ns())+".sqlite3")\ndb.backup(backup)\n'
        code+='snapshot={}\n'
        code+='''for table in ('observations','events','evidence','revisions'):
 rows=[tuple(r) for r in db.db.execute('SELECT * FROM '+table)]
 snapshot[table]=[dict(key=list(r[:2]) if table=='evidence' else r[0],sha256=hashlib.sha256(json.dumps(r,ensure_ascii=False).encode()).hexdigest()) for r in rows]
'''
        code+='root=pathlib.Path('+repr(release)+');root.mkdir(parents=True,exist_ok=True)\ndata='+repr(data)+'\n'
        code+='''for name,b64 in data.items():
 p=root/name;value=base64.b64decode(b64)
 if p.exists():
  if p.read_bytes()!=value:raise RuntimeError('immutable release collision')
 else:
  with p.open('xb') as f:f.write(value)
snapshot_path=backup.with_suffix('.row-hashes.json');snapshot_path.write_text(json.dumps(snapshot)+'\\n')
print(json.dumps(dict(files={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in data},backup=str(backup),snapshot=str(snapshot_path),integrity=db.integrity())))
db.close()
'''
        result=json.loads(ssh(code,timeout=60))
        if result['files']!=plan['files']:raise RuntimeError('remote hash mismatch')
        plan.update(result);REPORT.write_text(json.dumps(plan,indent=2)+'\n');print(json.dumps(plan,indent=2));return
    if not REPORT.exists():p.error('V2 not installed')
    installed=json.loads(REPORT.read_text())
    if installed['release']!=release:p.error('local sources changed; review/install new immutable release before running')
    if a.cmd in ('start','stop','status'):
        print(ssh(command=shlex.join(['python3','-B',release+'/control.py',a.cmd])),end='');return
    args=a.args[1:] if a.args[:1]==['--'] else a.args
    print(ssh(command=shlex.join(['python3','-B',release+'/runner.py',*args]),timeout=360),end='')

if __name__=='__main__':main()
