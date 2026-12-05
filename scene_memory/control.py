"""Control only this independent collector. No systemd/YOLO/network changes."""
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


def process(pid):
    try:return [v for v in Path('/proc/%d/cmdline'%pid).read_bytes().split(b'\0') if v]
    except OSError:return []


def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['start','stop','status'])
    a=p.parse_args();ROOT.mkdir(parents=True,exist_ok=True)
    lock=(ROOT/'control.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX)
    meta=ROOT/'collector-process.json'
    state=json.loads(meta.read_text()) if meta.exists() else {}
    pid=state.get('pid',0)
    argv=process(pid) if pid else []
    live=(str(state.get('script','')).encode() in argv and b'collect' in argv
          and str(ROOT).encode() in str(state.get('script','')).encode())
    if a.action=='start' and not live:
        script=str(Path(__file__).resolve().parent/'local_memory.py')
        child=subprocess.Popen([sys.executable,'-B',script,'collect'],stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        state=dict(pid=child.pid,script=script,started_unix=time.time());meta.write_text(json.dumps(state)+'\n')
        time.sleep(1)
        live=child.poll() is None
        if not live:raise RuntimeError('collector failed to start; run local_memory.py collect in foreground for details')
    if a.action=='stop' and live:
        os.kill(pid,signal.SIGTERM)
        for _ in range(60):
            if not process(pid):break
            time.sleep(.1)
        live=bool(process(pid))
        if live:raise RuntimeError('collector did not stop; not force-killed')
    output=dict(running=live,process=state,autostart_on_boot=False,recording=False)
    status=ROOT/'data/collector-status.json'
    if status.exists():
        output['last_status']=json.loads(status.read_text());output['status_age_s']=time.time()-output['last_status']['unix']
    print(json.dumps(output,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
