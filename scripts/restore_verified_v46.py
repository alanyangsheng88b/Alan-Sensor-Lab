#!/usr/bin/env python3
"""Restore the accepted V4.6 service configuration; never restore databases/firmware."""
import argparse,shlex,subprocess,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from runtime import CFG,RUN,ROOT,ssh_options,target
from discovery import verify
p=argparse.ArgumentParser();p.add_argument('--apply',action='store_true',help='restart accepted services; briefly interrupts pose');a=p.parse_args()
assert verify(CFG['host'],CFG['fingerprint'],RUN/'known_hosts'),'RDK fingerprint mismatch'
remote=r'''set -eu
b=/home/sunrise/.local/state/digua-recovery-20261115/verified
cd "$b"
for f in /etc/systemd/system/digua-yolo.service.d/*.conf; do
 test ! -f "$f" || case "$f" in */30-alan-pose-v3.conf|*/40-alan-pose-health.conf) true;; *) echo 'Unexpected service override; inspect before restore' >&2; exit 1;; esac
done
sha256sum -c SHA256SUMS
(cd /home/sunrise/digua-yolo-wireless/releases/pose-v46-health-299a58dc3f5f; sha256sum -c SHA256SUMS >/dev/null)
(cd /home/sunrise/digua-pose-v46/releases/v46-36ebbe409027809f; sha256sum -c SHA256SUMS >/dev/null)
'''
if a.apply:
 remote+=r'''sudo -n systemctl stop digua-pose-v46.service
ln -sfn releases/pose-v46-health-299a58dc3f5f /home/sunrise/digua-yolo-wireless/current
ln -sfn releases/v46-36ebbe409027809f /home/sunrise/digua-pose-v46/current
sudo -n mkdir -p /etc/systemd/system/digua-yolo.service.d
for f in digua-yolo.service digua-pose-v46.service digua-yolo-voice.service; do sudo -n install -m 644 "$f" "/etc/systemd/system/$f"; done
for f in 30-alan-pose-v3.conf 40-alan-pose-health.conf; do sudo -n install -m 644 "$f" "/etc/systemd/system/digua-yolo.service.d/$f"; done
sudo -n systemctl daemon-reload
sudo -n systemctl restart digua-yolo.service
sudo -n systemctl enable --now digua-yolo.service digua-pose-v46.service digua-yolo-voice.service
'''
remote+='echo VERIFIED_V46_'+('RESTORED' if a.apply else 'PREFLIGHT_PASS')+'\n'
r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes','-o','IdentitiesOnly=yes','-i',str(ROOT/'.private/ssh/rdk_ed25519'),target(),'bash -c '+shlex.quote(remote)],capture_output=True,text=True,timeout=90)
print(r.stdout);print(r.stderr,file=sys.stderr);raise SystemExit(r.returncode)
