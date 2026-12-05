#!/usr/bin/env python3
"""Explicit deployment only. Daily startup never uploads or replaces board code."""
import sys,json,hashlib,tarfile,io,subprocess,shlex,argparse,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from runtime import ROOT,CFG,RUN,ssh_options,target,ensure_ssh
NAMES=['yolo_stream.py','ai_models.py','camera_yolov5.py','person_interaction.py','pose_overlay.py','gesture_adapter.py','tros_live_worker.py','wireless_link.py']
def bundle():
 files={name:(ROOT/'scripts'/name).read_bytes() for name in NAMES}
 for name,relative in {'comparison.html':'results/ai-audit/模型测试对比.html','inventory.html':'results/ai-audit/完整资源盘点.html','interaction-report.html':'results/interaction/交互Demo验收.html'}.items():
  files[name]=(ROOT/relative).read_bytes()
 hashes={n:hashlib.sha256(b).hexdigest() for n,b in files.items()}
 release='20261022-'+hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()[:12]
 files['SHA256SUMS']=(''.join(h+'  '+n+'\n' for n,h in hashes.items())).encode()
 files['digua-yolo.service']=(ROOT/'deployment/digua-yolo.service').read_bytes()
 files['.pair-key']=(ROOT/'.private/wireless-key').read_bytes()
 data=io.BytesIO()
 with tarfile.open(fileobj=data,mode='w:gz') as t:
  for n,b in files.items():
   info=tarfile.TarInfo(n);info.mode=0o600;info.size=len(b);t.addfile(info,io.BytesIO(b))
 return release,data.getvalue(),hashes

def main():
 ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--apply',action='store_true');a=ap.parse_args()
 release,data,hashes=bundle();root='/home/sunrise/digua-yolo-wireless';dest=root+'/releases/'+release
 plan={'release':release,'destination':dest,'old_project_untouched':'/home/sunrise/digua-yolo','new_unit':'/etc/systemd/system/digua-yolo.service','key_path':'/home/sunrise/.config/digua-yolo/wireless-key','hashes':hashes,'operation':'create versioned release, atomic current link, enable/start system service; no package/model/network changes'}
 (ROOT/'validation/2026-10-22-wireless/rdk-deployment-plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n')
 if not a.apply:print(json.dumps(plan,ensure_ascii=False,indent=2));return
 ensure_ssh()
 # Refuse replacing any existing service; an upgrade requires a separately reviewed plan.
 remote='''set -eu
umask 077
base=/home/sunrise/digua-yolo-wireless
release=RELEASE
unit=/etc/systemd/system/digua-yolo.service
if test -e "$unit"; then echo 'Existing service: stop and review upgrade'; exit 20; fi
mkdir -p "$base/releases/$release"
tar -xzf - -C "$base/releases/$release"
cd "$base/releases/$release"
sha256sum -c SHA256SUMS
python3 -B -c 'import ast,pathlib; [ast.parse(p.read_text()) for p in pathlib.Path(".").glob("*.py")]'
mkdir -p /home/sunrise/.config/digua-yolo
chmod 700 /home/sunrise/.config/digua-yolo
if test -e /home/sunrise/.config/digua-yolo/wireless-key; then cmp .pair-key /home/sunrise/.config/digua-yolo/wireless-key; else install -m 600 .pair-key /home/sunrise/.config/digua-yolo/wireless-key; fi
rm .pair-key
if test -e "$base/current" || test -L "$base/current"; then echo 'Existing current release: review first'; exit 21; fi
ln -s "releases/$release" "$base/current"
sudo -n install -m 644 digua-yolo.service "$unit"
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now digua-yolo.service
systemctl is-active digua-yolo.service
'''.replace('RELEASE',shlex.quote(release))
 r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),'bash -c '+shlex.quote(remote)],input=data,capture_output=True,timeout=90)
 log=r.stdout.decode(errors='replace')+r.stderr.decode(errors='replace');print(log)
 (ROOT/'validation/2026-10-22-wireless/rdk-install.txt').write_text(log)
 if r.returncode:raise RuntimeError('安装未完成，返回码'+str(r.returncode)+'。已有旧项目未覆盖。')
 CFG['wireless_enabled']=True;CFG['rdk_service']='digua-yolo.service';CFG['wireless_remote_dir']=root+'/current'
 (ROOT/'connection.json').write_text(json.dumps(CFG,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':main()
