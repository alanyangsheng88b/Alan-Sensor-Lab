#!/usr/bin/env python3
"""Reviewed activation tool. Default is dry-run; never flashes ESP or touches V3."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys
from release import BASE, ROOT, bundle, ssh


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('action', choices=('plan', 'activate', 'rollback'))
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--approved-release', help='exact reviewed v46-<hash>, required for activation')
    ap.add_argument('--allow-sidecar-cutover', action='store_true', help='requires new approval; stops V4.5 sidecar, never the detector')
    a = ap.parse_args()
    release, _, _ = bundle()
    dest = '/home/sunrise/digua-pose-v46/releases/'+release
    plan = {'release': release, 'path': dest, 'action': a.action,
            'dry_run': not a.apply, 'original_service_changed': False, 'esp_flash': False,
            'original_detector_service_changed': False,
            'v45_learning_sidecar_stopped_on_activation': a.action == 'activate',
            'database_policy': 'stop old sidecar, final online backup, atomic copy; refuse existing V46 database',
            'network_ssh_keys_partitions_changed': False}
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    if not a.apply or a.action == 'plan':
        return
    if a.action == 'activate':
        if not a.allow_sidecar_cutover or a.approved_release != release:
            ap.error('new approval of the exact release and --allow-sidecar-cutover are required')
        subprocess.run([sys.executable, str(BASE/'release.py'), '--stage'], check=True)
        q = shlex.quote(dest)
        script = ('set -eu\numask 077\n'
                  f'cd {q}\nsha256sum -c SHA256SUMS >/dev/null\n'
                  'test -r /home/sunrise/.config/digua-yolo/wireless-key\n'
                  'mkdir -p /home/sunrise/digua-pose-v46/data\n'
                  # Refuse ambiguous reactivation rather than choose an older DB.
                  'test ! -e /home/sunrise/digua-pose-v46/data/candidate.sqlite3 || { echo "V4.6 database already exists; explicit reconciliation required" >&2; exit 2; }\n'
                  'if systemctl is-active --quiet digua-pose-v46.service; then echo "V46 already active; use explicit rollback first" >&2; exit 2; fi\n'
                  'trap \'sudo -n systemctl disable --now digua-pose-v46.service >/dev/null 2>&1 || true; sudo -n systemctl enable --now digua-pose-v45.service >/dev/null 2>&1 || true\' EXIT\n'
                  'sudo -n systemctl disable --now digua-pose-v45.service\n'
                  "python3 - <<'BACKUP'\n"
                  'import pathlib,sqlite3\n'
                  "p=pathlib.Path('/home/sunrise/digua-pose-v46/data/candidate.sqlite3')\n"
                  "src=sqlite3.connect('file:/home/sunrise/digua-pose-v45/data/candidate.sqlite3?mode=ro',uri=True)\n"
                  "tmp=p.with_suffix('.new');dst=sqlite3.connect(tmp);src.backup(dst)\n"
                  "assert dst.execute('PRAGMA integrity_check').fetchone()[0]=='ok'\n"
                  "assert dst.execute('PRAGMA foreign_key_check').fetchone() is None\n"
                  'dst.close();src.close();tmp.chmod(0o600);tmp.replace(p)\n'
                  'BACKUP\n'
                  # The symlink belongs only to the new sidecar root.
                  f'ln -sfn {q} /home/sunrise/digua-pose-v46/current\n'
                  f'sudo -n install -m 644 {q}/rdk/digua-pose-v46.service /etc/systemd/system/digua-pose-v46.service\n'
                  'sudo -n systemctl daemon-reload\n'
                  'if ! sudo -n systemctl enable --now digua-pose-v46.service; then sudo -n systemctl disable --now digua-pose-v46.service; sudo -n systemctl enable --now digua-pose-v45.service; exit 1; fi\n'
                  'sleep 3\n'
                  'systemctl is-active digua-pose-v46.service\n'
                  'readlink -f /home/sunrise/digua-yolo-wireless/current\n'
                  'trap - EXIT\n')
    else:
        script = ('set -eu\n'
                  'sudo -n systemctl disable --now digua-pose-v46.service\n'
                  'sudo -n systemctl enable --now digua-pose-v45.service\n'
                  'readlink -f /home/sunrise/digua-yolo-wireless/current\n'
                  'systemctl is-active digua-yolo.service\n')
    result = ssh(script, timeout=40)
    (ROOT/'validation/2026-10-30-pose-v46'/('deployment-'+a.action+'.log')).write_bytes(result.stdout+result.stderr)
    result.check_returncode()
    print(a.action.upper(), 'complete; original V3 pointer was not changed')


if __name__ == '__main__':
    main()
