"""Install resources onto an already mounted card. Never formats or edits device blocks."""
from pathlib import Path
import argparse,json,hashlib,shutil
p=argparse.ArgumentParser();p.add_argument('mount',type=Path);p.add_argument('--apply',action='store_true');a=p.parse_args()
source=Path(__file__).resolve().parent/'sd_resources/alan/v46';manifest=json.loads((source/'manifest.json').read_text())
assert a.mount.is_dir() and not a.mount.is_symlink(),'Use an existing mounted SD directory'
for name,meta in manifest['files'].items():assert hashlib.sha256((source/name).read_bytes()).hexdigest()==meta['sha256'],name
print('Destination:',a.mount/'alan/v46','files:',len(manifest['files']),'apply:',a.apply)
if a.apply:
    dest=a.mount/'alan/v46';dest.mkdir(parents=True,exist_ok=True)
    for file in source.iterdir():
        target=dest/file.name
        if target.exists() and target.read_bytes()!=file.read_bytes():shutil.copy2(target,target.with_suffix(target.suffix+'.previous'))
        shutil.copy2(file,target)
        assert hashlib.sha256(target.read_bytes()).digest()==hashlib.sha256(file.read_bytes()).digest()
    print('PASS copied and verified; existing differing resources retained as .previous')
