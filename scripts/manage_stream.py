#!/usr/bin/env python3
"""Start/stop only the YOLO server belonging to this project."""
import argparse,fcntl,json,os,signal,subprocess,sys,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parent
PIDFILE=ROOT/'server.pid'
def owned(pid):
    try:
        cmd=Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        return Path(f'/proc/{pid}/cwd').resolve()==ROOT and any(Path(os.fsdecode(arg)).name=='yolo_stream.py' for arg in cmd if arg)
    except (OSError,ValueError): return False
def status():
    try:
        with urllib.request.urlopen('http://127.0.0.1:8080/status',timeout=2) as r: return json.load(r)
    except Exception: return None
def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['start','stop']);p.add_argument('--rotate',type=int,default=0,choices=[0,180]);a=p.parse_args()
    with (ROOT/'server.lock').open('w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        pid=int(PIDFILE.read_text()) if PIDFILE.exists() else 0
        if a.action=='stop':
            if owned(pid):
                os.kill(pid,signal.SIGTERM)
                for _ in range(300):
                    if not owned(pid):break
                    time.sleep(.1)
                if owned(pid): raise RuntimeError('server has not stopped; inspect before retrying')
            if PIDFILE.exists(): PIDFILE.unlink()
            print('project video server stopped');return
        if owned(pid):
            if status() is None: raise RuntimeError('owned server exists but HTTP unavailable; inspect logs/server.log')
            print('project video server already running');return
        if status() is not None: raise RuntimeError('port 8080 is occupied by an unowned server')
        (ROOT/'logs').mkdir(exist_ok=True)
        with (ROOT/'logs/server.log').open('ab') as log:
            proc=subprocess.Popen([sys.executable,'-u',str(ROOT/'yolo_stream.py'),'--rotate',str(a.rotate),'--output',str(ROOT/'logs/live')],cwd=ROOT,env={**os.environ,"OPENBLAS_NUM_THREADS":"1","OMP_NUM_THREADS":"1"},stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
        PIDFILE.write_text(str(proc.pid))
        for _ in range(60):
            r=status()
            if r and r.get('frames',0)>0 and not r.get('error'):print('video ready',json.dumps(r));return
            if proc.poll() is not None:raise RuntimeError('server exited; inspect logs/server.log')
            time.sleep(.2)
        raise RuntimeError('video startup timeout; inspect logs/server.log')
if __name__=='__main__':main()
