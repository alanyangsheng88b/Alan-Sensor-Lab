#!/usr/bin/env python3
"""Explicit isolated deployment and invocation using the existing pinned SSH session."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
FILES=('episodic.py','local_memory.py','recording.py','evaluate.py','control.py')


def bundle():
    return {name:base64.b64encode((ROOT/'scene_memory'/name).read_bytes()).decode() for name in FILES}


def ssh(code=None, command='python3 -B -', timeout=30):
    sys.path.insert(0,str(ROOT/'scripts'))
    from runtime import ssh_options,target
    r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),command],
        input=code,text=True,capture_output=True,timeout=timeout)
    if r.stderr:print(r.stderr[-1500:],file=sys.stderr)
    if r.returncode:raise RuntimeError('remote operation failed: '+str(r.returncode))
    return r.stdout


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('plan');sub.add_parser('install')
    for action in ('start','stop','status'):sub.add_parser(action)
    r=sub.add_parser('run');r.add_argument('args',nargs=argparse.REMAINDER)
    a=p.parse_args();data=bundle()
    digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    remote='/home/sunrise/digua-scene-memory/releases/v1-'+digest[:16]
    plan=dict(root='/home/sunrise/digua-scene-memory',release=remote,
        files={k:hashlib.sha256(base64.b64decode(v)).hexdigest() for k,v in data.items()},
        database='/home/sunrise/digua-scene-memory/data/memory.sqlite3',
        changes_existing_services=False,automatic_recording=False)
    if a.cmd=='plan':print(json.dumps(plan,indent=2));return
    if a.cmd=='install':
        code='import base64,hashlib,json,os,pathlib\nos.umask(0o077)\n'
        code+='root=pathlib.Path('+repr(remote)+');root.mkdir(parents=True,exist_ok=True)\n'
        code+='data='+repr(data)+'\n'
        code+='''for name,b64 in data.items():
 p=root/name;data_bytes=base64.b64decode(b64)
 if p.exists():
  if p.read_bytes()!=data_bytes:raise RuntimeError('immutable release collision')
 else:
  with p.open('xb') as f:f.write(data_bytes)
print(json.dumps({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob('*.py')}))
'''
        hashes=json.loads(ssh(code))
        if hashes!=plan['files']:raise RuntimeError('remote SHA256 mismatch')
        report=ROOT/'validation/2026-10-26-long-term-memory/deployment.json'
        report.write_text(json.dumps(plan,indent=2)+'\n');print(json.dumps(plan,indent=2));return
    if a.cmd in ('start','stop','status'):
        print(ssh(command=shlex.join(['python3','-B',remote+'/control.py',a.cmd])),end='');return
    args=a.args[1:] if a.args[:1]==['--'] else a.args
    if not args:p.error('CLI arguments required')
    command=shlex.join(['python3','-B',remote+'/local_memory.py',*args])
    print(ssh(command=command,timeout=360),end='')

if __name__=='__main__':main()
