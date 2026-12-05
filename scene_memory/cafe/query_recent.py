"""Query the shared V1 database via the cafe CLI, no second server."""
from pathlib import Path
import subprocess
import sys
import time

if __name__=='__main__':
    now=time.time()
    raise SystemExit(subprocess.call([sys.executable,str(Path(__file__).with_name('deploy.py')),
        'run','--','query','--start',str(now-600),'--end',str(now)]))
