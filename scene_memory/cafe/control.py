"""Independent cafe process control; original V1/YOLO services stay untouched."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT=Path.home()/'digua-scene-memory'


def argv(pid):
    try:return [v for v in Path('/proc/%d/cmdline'%pid).read_bytes().split(b'\0') if v]
    except OSError:return []


def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['start','stop','status'])
    a=p.parse_args();lock=(ROOT/'data/cafe-control.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX)
    meta=ROOT/'data/cafe-process.json';state=json.loads(meta.read_text()) if meta.exists() else {}
    pid=state.get('pid',0);args=argv(pid) if pid else []
    live=(state.get('script','').encode() in args and b'collect' in args and str(ROOT/'releases').encode() in state.get('script','').encode())
    if a.action=='start' and not live:
        script=str(Path(__file__).resolve().parent/'runner.py')
        child=subprocess.Popen([sys.executable,'-B',script,'collect'],stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        state=dict(pid=child.pid,script=script,start_unix=time.time());meta.write_text(json.dumps(state)+'\n')
        time.sleep(1);live=child.poll() is None
        if not live:raise RuntimeError('cafe process failed; run runner.py collect in foreground for details')
    if a.action=='stop' and live:
        os.kill(pid,signal.SIGTERM)
        for _ in range(60):
            if not argv(pid):break
            time.sleep(.1)
        live=bool(argv(pid))
        if live:raise RuntimeError('cafe process did not stop; no force kill')
    out=dict(running=live,process=state,autostart=False,recording=False)
    status=ROOT/'data/cafe-status.json'
    if status.exists():
        out['last_status']=json.loads(status.read_text());out['status_age_s']=time.time()-out['last_status']['unix']
        out['current_state']=out['last_status']['state'] if live and out['status_age_s']<2 else 'unknown'
    print(json.dumps(out,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
