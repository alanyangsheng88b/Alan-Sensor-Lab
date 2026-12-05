"""Repeatable read-only RDK audit; never starts services or reads credentials."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

REMOTE = r'''
import hashlib, importlib.util, json, os, pathlib, shutil, subprocess, time, urllib.request
def cmd(args):
 r=subprocess.run(args,capture_output=True,text=True,timeout=15)
 return dict(returncode=r.returncode,stdout=r.stdout[-16000:],stderr=r.stderr[-1000:])
def read(path):
 try:return pathlib.Path(path).read_text()[:12000]
 except OSError as e:return str(e)
def tree(pid):
 pending=[int(pid)];found=[]
 while pending and len(found)<32:
  p=pending.pop()
  if p in found:continue
  found.append(p)
  children=cmd(['pgrep','-P',str(p)])['stdout'].split()
  pending.extend(int(x) for x in children if x.isdigit())
 return {str(p):dict(stat=read('/proc/'+str(p)+'/stat'),status=read('/proc/'+str(p)+'/status')) for p in found}
def get():
 with urllib.request.urlopen('http://127.0.0.1:8080/status',timeout=3) as r:return json.load(r)
pid=cmd(['systemctl','show','digua-yolo.service','--property=MainPID','--value'])['stdout'].strip()
root=pathlib.Path('/home/sunrise/digua-yolo-wireless/current').resolve()
out=dict(unix=time.time(),clock_ticks=os.sysconf('SC_CLK_TCK'),uname=cmd(['uname','-a']),os_release=read('/etc/os-release'),
 rdk_version=read('/etc/version'),boot_id=read('/proc/sys/kernel/random/boot_id').strip(),
 packages=cmd(['dpkg-query','-W','-f=${Package} ${Version}\n','hobot*','tros*']),
 runtimes={n:bool(importlib.util.find_spec(n)) for n in ['hobot_dnn','hbm_runtime']},
 runtime_import=cmd(['python3','-c','from hobot_dnn import pyeasy_dnn; print(pyeasy_dnn.__file__)']),
 service=cmd(['systemctl','show','digua-yolo.service','-p','ActiveState','-p','SubState','-p','MainPID','-p','Restart','-p','WorkingDirectory']),
 camera=cmd(['v4l2-ctl','-d','/dev/video0','--all']),usb=cmd(['lsusb']),
 meminfo=read('/proc/meminfo'),disk=dict(zip(['total','used','free'],shutil.disk_usage('/home/sunrise'))),
 release=str(root),source_sha256={},models=[],samples=[])
for p in root.glob('*.py'):out['source_sha256'][p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
for p in pathlib.Path('/opt/hobot/model/x5/basic').glob('*yolo*.bin'):
 out['models'].append(dict(path=str(p),bytes=p.stat().st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest()))
for i in range(30):
 start=time.monotonic()
 try:
  s=get();out['samples'].append(dict(monotonic=start,unix=time.time(),status=s,
    process_stat=read('/proc/'+pid+'/stat'),process_status=read('/proc/'+pid+'/status'),process_tree=tree(pid),
    cpu_stat=read('/proc/stat').splitlines()[0],load=read('/proc/loadavg')))
 except Exception as e:out['samples'].append(dict(monotonic=start,error=str(e)))
 time.sleep(max(0,1-(time.monotonic()-start)))
print(json.dumps(out,ensure_ascii=False))
'''

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    from runtime import ssh_options, target
    result = subprocess.run(['ssh', *ssh_options(), '-o', 'BatchMode=yes', target(),
                             'python3 -B -'], input=REMOTE, text=True,
                            capture_output=True, timeout=100)
    if result.returncode:
        raise RuntimeError(result.stderr[-1000:])
    data = json.loads(result.stdout)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n')
    rows = [s for s in data['samples'] if 'status' in s]
    print(json.dumps(dict(output=str(a.output),samples=len(rows),release=data['release'],
                         runtimes=data['runtimes'],disk=data['disk']), ensure_ascii=False))

if __name__ == '__main__':
    main()
