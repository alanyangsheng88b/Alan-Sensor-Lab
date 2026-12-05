#!/usr/bin/env python3
"""Build a source-only versioned candidate; --apply stages, never activates it."""
import argparse,hashlib,io,json,shlex,subprocess,sys,tarfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'scripts'))
from runtime import ssh_options,target

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--apply',action='store_true');a=ap.parse_args()
    evidence=ROOT/'validation/2026-10-27-pose-v3'
    baseline=json.loads((ROOT/'validation/2026-10-27-pose/backup.json').read_text());files={}
    with tarfile.open(baseline['rdk_archive']) as t:
        for m in t.getmembers():
            if m.isfile() and m.name!='SHA256SUMS':files[m.name]=t.extractfile(m).read()
    for name in ['wireless_link.py','pose_wireless.py','pose_overlay.py','gesture_adapter.py']:files[name]=(ROOT/'scripts'/name).read_bytes()
    for name in ['__init__.py','engine.py','protocol.py','adapter.py','config.json']:files['pose/'+name]=(ROOT/'pose'/name).read_bytes()
    files['pose-v3-enabled']=b'V3: native59 -> transport19; preserve original models and count channel\n'
    hashes={k:hashlib.sha256(v).hexdigest() for k,v in files.items()}
    release='pose-v3-'+hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()[:12]
    files['SHA256SUMS']=''.join(f'{v}  {k}\n' for k,v in sorted(hashes.items())).encode()
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w:gz') as t:
        for name,data in sorted(files.items()):
            m=tarfile.TarInfo(name);m.size=len(data);m.mode=0o600;t.addfile(m,io.BytesIO(data))
    dest='/home/sunrise/digua-yolo-wireless/releases/'+release
    if not a.apply:print(json.dumps({'candidate':dest,'files':len(hashes),'activate':False},indent=2));return
    archive=ROOT/'.private/pose-candidate';archive.mkdir(mode=0o700,exist_ok=True);archive.chmod(0o700)
    bundle=archive/(release+'.tar.gz');bundle.write_bytes(buf.getvalue());bundle.chmod(0o600)
    script='set -eu\numask 077\nmkdir '+shlex.quote(dest)+'\ntar -xzf - -C '+shlex.quote(dest)+'\ncd '+shlex.quote(dest)+"\nsha256sum -c SHA256SUMS\npython3 -c 'import ast,pathlib; [ast.parse(p.read_text()) for p in pathlib.Path(\".\").rglob(\"*.py\")]'\nreadlink -f /home/sunrise/digua-yolo-wireless/current\n"
    r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),'bash -c '+shlex.quote(script)],input=buf.getvalue(),capture_output=True,timeout=30);print(r.stdout.decode());r.check_returncode()
    previous=r.stdout.decode().splitlines()[-1]
    plan={'version':3,'architecture':'native59_to_wire19','status':'STAGED_NOT_ACTIVE','candidate_release':dest,'previous_release':previous,'previous_model':'tros-body','files':hashes,'production_pointer_changed':False,'service_restarted':False,'firmware_written':False}
    (evidence/'rdk-candidate.json').write_text(json.dumps(plan,indent=2)+'\n')
if __name__=='__main__':main()
