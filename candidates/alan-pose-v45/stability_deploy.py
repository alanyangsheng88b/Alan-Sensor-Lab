"""Exact-plan activation/rollback; dry-run by default. No ESP/network operations."""
import argparse,hashlib,json,shlex
from pathlib import Path
from release import ROOT,ssh,bundle
from stability_release import PATCHES
OUT=ROOT/'validation/2026-11-12-pose-v46-stability'

def plan():
 primary=json.loads((OUT/'primary-deployment.json').read_text())
 for name,digest in primary['files'].items():
  source=ROOT/'deployment/40-alan-pose-health.conf' if name=='health-policy.conf' else ROOT/'scripts'/name
  if hashlib.sha256(source.read_bytes()).hexdigest()!=digest:raise ValueError('primary source changed; restage '+name)
 sidecar,_,_=bundle()
 value={'primary':primary['candidate'],'previous_primary':primary['previous'],
        'sidecar':'/home/sunrise/digua-pose-v46/releases/'+sidecar,
        'policy_sha256':primary['files']['health-policy.conf'],
        'reconciliation_sha256':hashlib.sha256(Path(__file__).with_name('reconcile_sidecars.py').read_bytes()).hexdigest(),
        'deployment_tool_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'database_policy':'compare old common columns; preserve retained V46 DB; stop on divergence; backup both',
        'rollback':'restore previous primary and policy; enable V45; retain both DBs',
        'hardware_flash':False,'network_changes':False,'expected_primary_restart':True}
 value['plan_id']=hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
 return value

def activate_script(p):
 q=shlex.quote
 return '''set -eu
umask 077
old=OLD
new=NEW
side=SIDE
base=/home/sunrise/digua-yolo-wireless
policy=/etc/systemd/system/digua-yolo.service.d/40-alan-pose-health.conf
receipt=/home/sunrise/digua-pose-v46/backups/stability-PLAN
mkdir -p /home/sunrise/digua-pose-v46/backups
test ! -e "$receipt"
test "$(readlink -f "$base/current")" = "$old"
systemctl is-active --quiet digua-yolo.service
systemctl is-active --quiet digua-pose-v45.service
if systemctl is-active --quiet digua-pose-v46.service; then echo 'Unexpected V46 running'; exit 2; fi
(cd "$new"; sha256sum -c SHA256SUMS >/dev/null)
(cd "$side"; sha256sum -c SHA256SUMS >/dev/null)
changed=0
mkdir "$receipt"
readlink -f /home/sunrise/digua-pose-v46/current > "$receipt/previous-sidecar" || true
if sudo -n test -f "$policy"; then sudo -n cat "$policy" > "$receipt/policy-before.conf"; fi
recover() {
 sudo -n systemctl disable --now digua-pose-v46.service >/dev/null 2>&1 || true
 if [ "$changed" = 1 ]; then
  ln -sfn "$old" "$base/current"
  if [ -f "$receipt/policy-before.conf" ]; then sudo -n install -m 644 "$receipt/policy-before.conf" "$policy"; else sudo -n rm -f "$policy"; fi
  sudo -n systemctl daemon-reload
  sudo -n systemctl restart digua-yolo.service || true
 fi
 previous_side=$(cat "$receipt/previous-sidecar")
 if [ -n "$previous_side" ]; then ln -sfn "$previous_side" /home/sunrise/digua-pose-v46/current; fi
 sudo -n systemctl enable --now digua-pose-v45.service >/dev/null 2>&1 || true
}
trap recover EXIT
sudo -n systemctl disable --now digua-pose-v45.service
python3 /home/sunrise/digua-pose-v46/reconcile_sidecars.py --old /home/sunrise/digua-pose-v45/data/candidate.sqlite3 --retained /home/sunrise/digua-pose-v46/data/candidate.sqlite3 --backup-directory "$receipt/databases"
sudo -n mkdir -p /etc/systemd/system/digua-yolo.service.d
sudo -n install -m 644 "$new/health-policy.conf" "$policy"
changed=1
ln -sfn "$new" "$base/current"
sudo -n systemctl daemon-reload
sudo -n systemctl restart digua-yolo.service
python3 - <<'CHECK'
import urllib.request,json,time
stable=0
for _ in range(75):
 try:
  s=json.load(urllib.request.urlopen('http://127.0.0.1:8080/status',timeout=1));w=s.get('wireless',{})
  good=s.get('model')=='tros-body' and time.time()-s.get('published_unix',0)<2 and w.get('esp_online') and w.get('ack_age_s',999)<3
 except Exception:good=False
 stable=stable+1 if good else 0
 if stable>=10:break
 time.sleep(1)
else:raise SystemExit('Fresh TROS and ESP ACK not sustained; rollback')
CHECK
ln -sfn "$side" /home/sunrise/digua-pose-v46/current
sudo -n install -m 644 "$side/rdk/digua-pose-v46.service" /etc/systemd/system/digua-pose-v46.service
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now digua-pose-v46.service
python3 - <<'CHECK'
import pathlib,json,time
p=pathlib.Path('/home/sunrise/digua-pose-v46/data/health.json')
for _ in range(30):
 try:
  h=json.loads(p.read_text())
  if time.time()-h.get('sampled_unix',0)<3 and h.get('control_bound') and h.get('source_fresh') and h.get('pose59',{}).get('packets',0)>0:break
 except (OSError,ValueError):pass
 time.sleep(1)
else:raise SystemExit('V46 actual pose stream unavailable; rollback')
CHECK
printf 'PLAN\n' > "$receipt/accepted-plan"
trap - EXIT
printf 'ACTIVATED PLAN\n'
'''.replace('OLD',q(p['previous_primary'])).replace('NEW',q(p['primary'])).replace('SIDE',q(p['sidecar'])).replace('PLAN',p['plan_id'])

def rollback_script(p):
 # Both DBs retained. No stale DB is copied back over user learning.
 return '''set -eu
receipt=/home/sunrise/digua-pose-v46/backups/stability-PLAN
policy=/etc/systemd/system/digua-yolo.service.d/40-alan-pose-health.conf
test -f "$receipt/accepted-plan"
sudo -n systemctl disable --now digua-pose-v46.service
ln -sfn OLD /home/sunrise/digua-yolo-wireless/current
if [ -f "$receipt/policy-before.conf" ]; then sudo -n install -m 644 "$receipt/policy-before.conf" "$policy"; else sudo -n rm -f "$policy"; fi
sudo -n systemctl daemon-reload
sudo -n systemctl restart digua-yolo.service
previous_side=$(cat "$receipt/previous-sidecar")
if [ -n "$previous_side" ]; then ln -sfn "$previous_side" /home/sunrise/digua-pose-v46/current; fi
sudo -n systemctl enable --now digua-pose-v45.service
printf 'ROLLED_BACK; both databases retained\n'
'''.replace('PLAN',p['plan_id']).replace('OLD',shlex.quote(p['previous_primary']))

def main():
 ap=argparse.ArgumentParser();ap.add_argument('action',choices=['plan','activate','rollback']);ap.add_argument('--apply',action='store_true');ap.add_argument('--approved-plan');a=ap.parse_args();p=plan()
 (OUT/'controlled-deployment.json').write_text(json.dumps(p,indent=2)+'\n')
 print(json.dumps(dict(p,action=a.action,dry_run=not a.apply),indent=2),flush=True)
 if not a.apply or a.action=='plan':return
 if a.approved_plan!=p['plan_id']:raise ValueError('exact reviewed plan approval required')
 if a.action=='activate':
  r=ssh('umask 077; cat > /home/sunrise/digua-pose-v46/reconcile_sidecars.py',(Path(__file__).with_name('reconcile_sidecars.py')).read_bytes(),timeout=10);r.check_returncode()
 script=activate_script(p) if a.action=='activate' else rollback_script(p)
 r=ssh(script,timeout=240);(OUT/('production-'+a.action+'.log')).write_bytes(r.stdout+r.stderr);r.check_returncode()
 print(r.stdout.decode())
if __name__=='__main__':main()
