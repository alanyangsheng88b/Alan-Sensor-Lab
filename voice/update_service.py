#!/usr/bin/env python3
"""Prepare a versioned MCP update; --apply requires explicit user approval."""
import sys,json,hashlib,io,tarfile,subprocess,shlex,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from runtime import ROOT,ensure_ssh,ssh_options,target

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--apply',action='store_true');a=p.parse_args()
 names=['mcp_server.py','cloud_pipe.py','vision.py','vlm_provider.py']
 files={n:(ROOT/'voice'/n).read_bytes() for n in names}
 hashes={n:hashlib.sha256(b).hexdigest() for n,b in files.items()}
 release='alan-'+hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()[:12]
 plan={'release':release,'hashes':hashes,'operation':'new immutable code release + atomic current switch + existing voice service restart; old release retained; no detector/network/unit/ESP changes; no VLM config or image uploads','rollback':'restore previous current symlink and restart digua-yolo-voice.service'}
 dest=ROOT/'validation/2026-10-23-alan-vision';dest.mkdir(exist_ok=True)
 (dest/'update-plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n')
 if not a.apply:print(json.dumps(plan,ensure_ascii=False,indent=2));return
 ensure_ssh();b=io.BytesIO()
 files['SHA256SUMS']=''.join(f'{h}  {n}\n' for n,h in hashes.items()).encode()
 with tarfile.open(fileobj=b,mode='w:gz') as t:
  for n,data in files.items():
   i=tarfile.TarInfo(n);i.size=len(data);i.mode=0o600;t.addfile(i,io.BytesIO(data))
 command='''set -eu
umask 077
base=/home/sunrise/digua-yolo-voice
release=RELEASE
cd "$base"
old=$(readlink current)
test -n "$old"
test ! -e "releases/$release"
mkdir "releases/$release"
tar xzf - -C "releases/$release"
(cd "releases/$release"; sha256sum -c SHA256SUMS; python3 -B -c 'import ast,pathlib; [ast.parse(p.read_text()) for p in pathlib.Path(".").glob("*.py")]'; python3 -B -c 'from mcp_server import MCPServer; from vision import SceneReader; from vlm_provider import configured_provider; s=MCPServer(vision=SceneReader()); s.initialized=True; assert len(s.handle({"jsonrpc":"2.0","id":1,"method":"tools/list"})["result"]["tools"])==2')
printf '%s\\n' "$old" > "releases/$release/previous-current.txt"
ln -s "releases/$release" current.next
mv -Tf current.next current
if sudo -n systemctl restart digua-yolo-voice.service && systemctl is-active --quiet digua-yolo-voice.service; then
 echo 'ALAN_CODE_ACTIVE: cloud VLM not configured by this operation'
else
 ln -s "$old" current.rollback; mv -Tf current.rollback current
 sudo -n systemctl restart digua-yolo-voice.service
 echo 'ROLLED_BACK' >&2; exit 1
fi
'''.replace('RELEASE',shlex.quote(release))
 r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),'bash -c '+shlex.quote(command)],input=b.getvalue(),capture_output=True,timeout=35)
 text=r.stdout.decode(errors='replace')+r.stderr.decode(errors='replace');print(text)
 (dest/'update-result.txt').write_text(text)
 if r.returncode:raise SystemExit(r.returncode)
 (ROOT/'voice/installed-release.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2)+'\n')
if __name__=='__main__':main()
