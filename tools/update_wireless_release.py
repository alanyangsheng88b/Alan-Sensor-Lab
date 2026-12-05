#!/usr/bin/env python3
"""Explicit, versioned application repair; preserves old releases and the unit."""
import sys,subprocess,shlex,json,time,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from runtime import ROOT,CFG,ensure_ssh,ssh_options,target
from install_wireless import bundle
ap=argparse.ArgumentParser();ap.add_argument('--apply',action='store_true');a=ap.parse_args();release,data,hashes=bundle()
if not a.apply:print(json.dumps({'new_release':release,'hashes':hashes,'unit_and_old_releases_unchanged':True},indent=2));raise SystemExit(0)
ensure_ssh()
remote='''set -eu
umask 077
base=/home/sunrise/digua-yolo-wireless
release=RELEASE
test -L "$base/current"
test -f /etc/systemd/system/digua-yolo.service
previous=$(readlink "$base/current")
mkdir -p "$base/releases/$release"
tar xzf - -C "$base/releases/$release"
cd "$base/releases/$release"
sha256sum -c SHA256SUMS
python3 -B -c 'import ast,pathlib; [ast.parse(p.read_text()) for p in pathlib.Path(".").glob("*.py")]'
cmp .pair-key /home/sunrise/.config/digua-yolo/wireless-key
rm .pair-key
cmp digua-yolo.service /etc/systemd/system/digua-yolo.service
ln -s "releases/$release" "$base/.current-next"
mv -Tf "$base/.current-next" "$base/current"
sudo -n systemctl restart digua-yolo.service
printf 'previous=%s\\ncurrent=%s\\n' "$previous" "releases/$release"
systemctl is-active digua-yolo.service
'''.replace('RELEASE',shlex.quote(release))
r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),'bash -c '+shlex.quote(remote)],input=data,capture_output=True,timeout=90)
text=r.stdout.decode(errors='replace')+r.stderr.decode(errors='replace');print(text)
out=ROOT/'validation/2026-10-23-hotspot';out.mkdir(exist_ok=True);(out/'rdk-release-update.json').write_text(json.dumps({'release':release,'hashes':hashes,'returncode':r.returncode,'output':text,'time':time.time()},indent=2)+'\n')
if r.returncode:raise SystemExit(r.returncode)
