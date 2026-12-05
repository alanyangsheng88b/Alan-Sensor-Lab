#!/usr/bin/env python3
"""Explicit install only; never changes the existing detector or ESP firmware."""
import sys,json,hashlib,io,tarfile,subprocess,shlex,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from runtime import ROOT,CFG,ssh_options,target,ensure_ssh

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--apply',action='store_true');a=ap.parse_args()
 files={n:(ROOT/'voice'/n).read_bytes() for n in ['mcp_server.py','cloud_pipe.py','vision.py','vlm_provider.py']};files['digua-yolo-voice.service']=(ROOT/'voice/deployment/digua-yolo-voice.service').read_bytes()
 hashes={n:hashlib.sha256(b).hexdigest() for n,b in files.items()};release='v1-'+hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()[:12]
 plan={'release':release,'directory':'/home/sunrise/digua-yolo-voice/releases/'+release,'new_unit':'/etc/systemd/system/digua-yolo-voice.service','private_config':'/home/sunrise/.config/digua-yolo/voice-mcp.json','hashes':hashes,'operation':'create separate read-only MCP service, use already installed websockets15.0.1; no packages/network/detector/ESP changes'}
 (ROOT/'validation/2026-10-23-three-device/install-plan.json').write_text(json.dumps(plan,indent=2)+'\n')
 if not a.apply:print(json.dumps(plan,ensure_ascii=False,indent=2));return
 ensure_ssh();files['voice-mcp.json']=(ROOT/'.private/voice-mcp.json').read_bytes();files['SHA256SUMS']=(''.join(h+'  '+n+'\n' for n,h in hashes.items())).encode();b=io.BytesIO()
 with tarfile.open(fileobj=b,mode='w:gz') as t:
  for n,data in files.items():
   i=tarfile.TarInfo(n);i.size=len(data);i.mode=0o600;t.addfile(i,io.BytesIO(data))
 cmd='''set -eu
umask 077
base=/home/sunrise/digua-yolo-voice
release=RELEASE
test ! -e /etc/systemd/system/digua-yolo-voice.service
test ! -e "$base/current"
python3 -B -c 'import websockets; assert websockets.__version__=="15.0.1"'
mkdir -p "$base/releases/$release"
tar xzf - -C "$base/releases/$release"
cd "$base/releases/$release"
sha256sum -c SHA256SUMS
python3 -B -c 'import ast,pathlib; [ast.parse(p.read_text()) for p in pathlib.Path(".").glob("*.py")]'
mkdir -p /home/sunrise/.config/digua-yolo
chmod 700 /home/sunrise/.config/digua-yolo
if test -e /home/sunrise/.config/digua-yolo/voice-mcp.json; then cmp voice-mcp.json /home/sunrise/.config/digua-yolo/voice-mcp.json; else install -m 600 voice-mcp.json /home/sunrise/.config/digua-yolo/voice-mcp.json; fi
rm voice-mcp.json
ln -s "releases/$release" "$base/current"
sudo -n install -m 644 digua-yolo-voice.service /etc/systemd/system/digua-yolo-voice.service
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now digua-yolo-voice.service
systemctl is-active digua-yolo-voice.service
'''.replace('RELEASE',shlex.quote(release))
 r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),'bash -c '+shlex.quote(cmd)],input=b.getvalue(),capture_output=True,timeout=30)
 text=r.stdout.decode(errors='replace')+r.stderr.decode(errors='replace');print(text);(ROOT/'validation/2026-10-23-three-device/install-result.txt').write_text(text)
 if r.returncode:raise SystemExit(r.returncode)
 c=json.loads((ROOT/'connection.json').read_text());c['voice_enabled']=True;c['voice_service']='digua-yolo-voice.service';(ROOT/'connection.json').write_text(json.dumps(c,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':main()
