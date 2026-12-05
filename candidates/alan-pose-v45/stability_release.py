"""Reviewable primary-service source staging; never starts or restarts services."""
import argparse,hashlib,io,json,shlex,tarfile
from pathlib import Path
from release import ssh,ROOT

PATCHES=['yolo_stream.py','ai_models.py','tros_live_worker.py','tros_health.py','camera_capture.py','health_monitor.py','health.html','health-policy.conf']
OUT=ROOT/'validation/2026-11-12-pose-v46-stability'
PREVIOUS='/home/sunrise/digua-yolo-wireless/releases/pose-v3-7f3b31040aa9'

def main():
 p=argparse.ArgumentParser();p.add_argument('--stage',action='store_true');a=p.parse_args()
 files={n:((ROOT/'deployment/40-alan-pose-health.conf') if n=='health-policy.conf' else ROOT/'scripts'/n).read_bytes() for n in PATCHES};hashes={n:hashlib.sha256(b).hexdigest() for n,b in files.items()}
 release='pose-v46-health-'+hashlib.sha256(json.dumps({'previous':PREVIOUS,'patches':hashes},sort_keys=True).encode()).hexdigest()[:12]
 dest='/home/sunrise/digua-yolo-wireless/releases/'+release
 manifest={'release':release,'candidate':dest,'previous':PREVIOUS,'files':hashes,'production_changed':False,'service_restarted':False,'firmware_written':False,'phone_direct_access':'not exposed; existing authenticated SSH preview only','activation_requires_new_permission':True}
 OUT.mkdir(parents=True,exist_ok=True);(OUT/'primary-deployment.json').write_text(json.dumps(manifest,indent=2)+'\n')
 if a.stage:
  buf=io.BytesIO()
  with tarfile.open(fileobj=buf,mode='w:gz') as t:
   for n,b in files.items():
    item=tarfile.TarInfo(n);item.size=len(b);item.mode=0o600;t.addfile(item,io.BytesIO(b))
   checks=''.join(h+'  '+n+'\n' for n,h in hashes.items()).encode();item=tarfile.TarInfo('PATCH-SHA256SUMS');item.size=len(checks);item.mode=0o600;t.addfile(item,io.BytesIO(checks))
  script='set -eu\numask 077\nold='+shlex.quote(PREVIOUS)+'\nnew='+shlex.quote(dest)+'''\ntest "$(readlink -f /home/sunrise/digua-yolo-wireless/current)" = "$old"
(cd "$old"; sha256sum -c SHA256SUMS >/dev/null)
if [ ! -d "$new" ]; then cp -a "$old" "$new"; fi
tar -xzf - -C "$new"
cd "$new"
sha256sum -c PATCH-SHA256SUMS
python3 - <<'MERGE'
from pathlib import Path
checks={}
for line in Path('SHA256SUMS').read_text().splitlines():
 h,n=line.split('  ',1);checks[n]=h
for line in Path('PATCH-SHA256SUMS').read_text().splitlines():
 h,n=line.split('  ',1);checks[n]=h
Path('SHA256SUMS').write_text(''.join(h+'  '+n+'\\n' for n,h in sorted(checks.items())))
MERGE
sha256sum -c SHA256SUMS >/dev/null
python3 -c 'import ast,pathlib;[ast.parse(p.read_text()) for p in pathlib.Path(".").glob("*.py")]'
readlink -f /home/sunrise/digua-yolo-wireless/current
systemctl show digua-yolo.service -p MainPID -p NRestarts
'''
  r=ssh(script,buf.getvalue(),timeout=25);(OUT/'primary-stage.log').write_bytes(r.stdout+r.stderr);r.check_returncode();manifest['staged']=True;(OUT/'primary-deployment.json').write_text(json.dumps(manifest,indent=2)+'\n')
 print(json.dumps(manifest,indent=2))
if __name__=='__main__':main()
