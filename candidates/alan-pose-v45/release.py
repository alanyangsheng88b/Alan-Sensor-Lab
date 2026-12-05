#!/usr/bin/env python3
"""Source/model-only staging and bounded shadow. No production activation or flash."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent.parent
sys.path.insert(0, str(ROOT/'scripts'))
from runtime import ssh_options, target


def bundle():
    files = {}
    for directory in ('rdk', 'models'):
        for p in sorted((BASE/directory).rglob('*')):
            if p.is_file() and '__pycache__' not in p.parts and (p.suffix in ('.py', '.json', '.onnx', '.md', '.txt', '.sql', '.service') or p.name.endswith('LICENSE')):
                files[str(p.relative_to(BASE))] = p.read_bytes()
    hashes = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
    release = 'v46-'+hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()[:16]
    files['SHA256SUMS'] = ''.join(f'{v}  {k}\n' for k, v in sorted(hashes.items())).encode()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as archive:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o600
            archive.addfile(info, io.BytesIO(data))
    return release, hashes, buf.getvalue()


def ssh(script, data=None, timeout=30):
    # Existing key and fixed known-host pin; no ensure_ssh/network reconfiguration.
    cmd = ['ssh', *ssh_options(), '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes',
           '-i', str(ROOT/'.private/ssh/rdk_ed25519'), target(), 'bash -c '+shlex.quote(script)]
    return subprocess.run(cmd, input=data, capture_output=True, timeout=timeout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', action='store_true')
    ap.add_argument('--shadow', action='store_true', help='stage then run 40s without control socket')
    a = ap.parse_args()
    release, hashes, archive = bundle()
    dest = '/home/sunrise/digua-pose-v46/releases/'+release
    plan = {'candidate': dest, 'files': hashes, 'esp_written': False, 'production_changed': False,
            'default': 'DRY_RUN', 'shadow_control_socket': False}
    evidence = ROOT/'validation/2026-10-30-pose-v46'
    (evidence/'release-plan.json').write_text(json.dumps(plan, indent=2)+'\n')
    if not (a.stage or a.shadow):
        print(json.dumps(plan, indent=2))
        return
    private = ROOT/'.private/pose-v46'
    private.mkdir(mode=0o700, exist_ok=True)
    packed = private/(release+'.tar.gz')
    packed.write_bytes(archive)
    packed.chmod(0o600)
    q = shlex.quote(dest)
    script = ('set -eu\numask 077\n'
              'mkdir -p /home/sunrise/digua-pose-v46/releases\n'
              f'if [ ! -d {q} ]; then mkdir {q}; tar -xzf - -C {q}; fi\n'
              f'cd {q}\nsha256sum -c SHA256SUMS\n'
              "python3 -c 'import ast,pathlib; [ast.parse(p.read_text()) for p in pathlib.Path(\"rdk\").rglob(\"*.py\")]'\n"
              'readlink -f /home/sunrise/digua-yolo-wireless/current\n'
              'systemctl show digua-yolo.service -p MainPID -p NRestarts\n')
    r = ssh(script, archive)
    (evidence/'stage.log').write_bytes(r.stdout+r.stderr)
    r.check_returncode()
    plan['default'] = 'STAGED_NOT_ACTIVE'
    (evidence/'release-plan.json').write_text(json.dumps(plan, indent=2)+'\n')
    if a.shadow:
        # Commands contain only fixed/hashed paths; no credentials are copied.
        model = next(iter(sorted((BASE/'models').glob('*.onnx'))), None)
        modelarg = (' --model '+shlex.quote(dest+'/models/'+model.name)) if model else ''
        run = (f'set -eu\numask 077\ncd {q}\nmkdir -p shadow\n'
               f'OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 timeout 55s python3 rdk/service.py --database shadow/candidate.sqlite3 --evidence shadow/report.json --seconds 40{modelarg}\n'
               'cat shadow/report.json\n')
        r = ssh(run, timeout=60)
        (evidence/'rdk-shadow-console.log').write_bytes(r.stderr)
        if r.stdout:
            (evidence/'rdk-shadow.json').write_bytes(r.stdout)
        r.check_returncode()
    print('STAGED_NOT_ACTIVE', dest)


if __name__ == '__main__':
    main()
