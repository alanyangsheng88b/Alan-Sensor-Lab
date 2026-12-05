"""Stage a bounded isolated ROS worker; never activate a production release."""
import io,tarfile,json,hashlib,shlex
from pathlib import Path
from release import ssh,ROOT

def main():
 names=['tros_live_worker.py','tros_health.py','gesture_adapter.py','pose_overlay.py','stability_probe.py']
 hashes={n:hashlib.sha256((ROOT/'scripts'/n).read_bytes()).hexdigest() for n in names}
 digest=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()[:12]
 dest='/home/sunrise/digua-pose-v46/shadows/stability-'+digest
 blob=io.BytesIO()
 with tarfile.open(fileobj=blob,mode='w:gz') as t:
  for n in names:t.add(ROOT/'scripts'/n,arcname=n)
 r=ssh('umask 077; mkdir -p '+shlex.quote(dest)+'; tar -xzf - -C '+shlex.quote(dest),blob.getvalue(),timeout=12);r.check_returncode()
 script="""set -eu
cd DEST
umask 077
test ! -e launch.json
nohup bash -c 'source /opt/tros/humble/setup.bash; export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1; exec timeout --signal=INT --kill-after=10 1845s nice -n 10 /usr/bin/python3 tros_live_worker.py --domain 88 --fps 10 --output DEST/data' >worker-console.log 2>&1 </dev/null & worker=$!
nohup python3 stability_probe.py --worker-dir DEST/data --output DEST/observation --seconds 1800 >probe.log 2>&1 </dev/null & probe=$!
printf '{"worker_wrapper":%s,"probe":%s}\n' "$worker" "$probe" > launch.json
cat launch.json
""".replace('DEST',dest)
 r=ssh(script,timeout=12);r.check_returncode()
 out=ROOT/'validation/2026-11-12-pose-v46-stability'
 d={'path':dest,'files':hashes,'processes':json.loads(r.stdout),'production_changed':False,'ROS_domain':88,'actual_ESP_packets':0,'requested_observation_s':1800}
 (out/'final-shadow-stage.json').write_text(json.dumps(d,indent=2)+'\n');print(json.dumps(d,indent=2))
if __name__=='__main__':main()
