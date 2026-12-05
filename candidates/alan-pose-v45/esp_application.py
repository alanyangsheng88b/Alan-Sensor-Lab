#!/usr/bin/env python3
"""Application-only guarded flash/rollback helper. Dry-run never opens a port."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import time

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent.parent
MAC = 'REPLACE_WITH_VERIFIED_SCREEN_MAC'
OFFSET, CAPACITY, SNAPSHOT = 0x10000, 0x100000, 0x110000


def plan(image, approved=None):
    image = Path(image).resolve()
    data = image.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if not data or len(data) > CAPACITY or data[0] != 0xe9:
        raise ValueError('not a fitting ESP application image')
    if approved is not None and approved != digest:
        raise ValueError('approved image SHA differs')
    return {'image': str(image), 'sha256': digest, 'bytes': len(data), 'offset': OFFSET,
            'erase_end_exclusive': OFFSET+((len(data)+4095)//4096)*4096,
            'expected_mac': MAC, 'partition_table_write': False, 'erase_all': False}


def partition_ok(snapshot):
    for offset in range(0x8000, 0x9000, 32):
        magic, kind, subtype, app_offset, size = struct.unpack_from('<HBBII', snapshot, offset)
        if magic == 0x50aa and kind == 0 and subtype == 0:
            return app_offset == OFFSET and size == CAPACITY
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--image', required=True, help='candidate bin or verified full application rollback bin')
    ap.add_argument('--port')
    ap.add_argument('--idf-python', help='Python from the pinned IDF5.4.1 build result')
    ap.add_argument('--baud', type=int, choices=(57600, 115200), default=115200)
    ap.add_argument('--apply', action='store_true', help='requires explicit user authorization; resets screen')
    ap.add_argument('--approved-sha')
    a = ap.parse_args()
    info = plan(a.image, a.approved_sha)
    print(json.dumps(dict(info, dry_run=not a.apply), indent=2))
    if not a.apply:
        return
    if not a.port or not a.idf_python or a.approved_sha != info['sha256']:
        ap.error('apply requires exact approved-sha, explicit port and pinned idf-python')
    private = ROOT/'.private/pose-v45'/('flash-'+str(time.time_ns()))
    private.mkdir(parents=True, mode=0o700)
    def run(command, first=False, reset=False):
        args = [a.idf_python, '-m', 'esptool', '--chip', 'esp32s3', '--port', a.port,
                '--baud', str(a.baud), '--before', 'default_reset' if first else 'no_reset',
                '--after', 'hard_reset' if reset else 'no_reset', *command]
        p = subprocess.run(args, capture_output=True, text=True, timeout=240)
        with (private/'esptool.log').open('a') as log:
            log.write(p.stdout+p.stderr)
        (private/'esptool.log').chmod(0o600)
        p.check_returncode()
        return p.stdout+p.stderr
    identity = run(['read_mac'], first=True)
    found = re.findall(r'MAC:\s*([0-9a-f:]{17})', identity, flags=re.I)
    if not found or any(v.lower() != MAC for v in found):
        raise RuntimeError('wrong/unverified physical screen; nothing written')
    before, after = private/'before.bin', private/'after.bin'
    def snapshot(path, reset=False):
        # Small independently retried reads avoid discarding a complete backup
        # after a transient CH340 receive error. Never retry application writes.
        parts = []
        for offset in range(0, SNAPSHOT, 0x10000):
            part = private/(path.stem+'-'+hex(offset)+'.part')
            for attempt in range(3):
                try:
                    run(['read_flash', hex(offset), '0x10000', str(part)],
                        reset=reset and offset+0x10000 == SNAPSHOT)
                    part.chmod(0o600)
                    data = part.read_bytes()
                    if len(data) != 0x10000:
                        raise ValueError('short snapshot chunk')
                    break
                except (subprocess.CalledProcessError, ValueError):
                    if attempt == 2:
                        raise
            parts.append(data)
            print('verified read chunk', path.stem, hex(offset), flush=True)
        path.write_bytes(b''.join(parts))
        path.chmod(0o600)
    snapshot(before)
    before.chmod(0o600)
    original = before.read_bytes()
    if len(original) != SNAPSHOT or not partition_ok(original):
        raise RuntimeError('live factory offset/size mismatch; nothing written')
    if hashlib.sha256(Path(info['image']).read_bytes()).hexdigest() != info['sha256']:
        raise RuntimeError('image changed since approval; nothing written')
    # No partition table, bootloader or NVS is ever passed to write_flash.
    run(['write_flash', '0x10000', info['image']])
    run(['verify_flash', '0x10000', info['image']])
    snapshot(after, reset=True)
    after.chmod(0o600)
    observed = after.read_bytes()
    protected = len(observed) == SNAPSHOT and original[:OFFSET] == observed[:OFFSET] and original[info['erase_end_exclusive']:] == observed[info['erase_end_exclusive']:]
    image_equal = observed[OFFSET:OFFSET+info['bytes']] == Path(info['image']).read_bytes()
    evidence = dict(info, protected_equal=protected, application_equal=image_equal,
                    status='PASS' if protected and image_equal else 'FAIL', backup=str(before),
                    backup_sha256=hashlib.sha256(original).hexdigest())
    (private/'result.json').write_text(json.dumps(evidence, indent=2)+'\n')
    (private/'result.json').chmod(0o600)
    print(json.dumps(evidence, indent=2))
    if not (protected and image_equal):
        raise RuntimeError('readback/protection verification failed; keep backups, inspect before retry')


if __name__ == '__main__':
    main()
