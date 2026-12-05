#!/usr/bin/env python3
"""Inspect Flash dumps and plan an explicit, guarded single-factory migration.

No device is opened without --apply. A migration takes or reuses and verifies a complete
16MiB snapshot, preserves boot/NVS/PHY, and never erases the whole chip.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
FLASH = 0x1000000
TABLE = 0x8000
APP = 0x10000
MAC = 'REPLACE_WITH_VERIFIED_SCREEN_MAC'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def partitions(data):
    if len(data) < 0x9000:
        raise ValueError('snapshot does not contain the complete partition sector')
    result = []
    entries = bytearray()
    md5_seen = False
    for off in range(TABLE, TABLE+0x1000, 32):
        row = data[off:off+32]
        magic = struct.unpack_from('<H', row)[0]
        if magic == 0xebeb:
            if row[16:32] != hashlib.md5(entries).digest():
                raise ValueError('partition-table MD5 mismatch')
            md5_seen = True
            break
        if magic == 0xffff:
            break
        if magic != 0x50aa:
            raise ValueError('invalid partition-table magic')
        _, typ, sub, start, size, name, flags = struct.unpack('<HBBII16sI', row)
        if not size or start < 0x9000 or start+size > FLASH or start % (0x10000 if typ == 0 else 0x1000):
            raise ValueError('invalid partition range/alignment')
        result.append(dict(name=name.rstrip(b'\0').decode('ascii'), type=typ, subtype=sub,
                           offset=start, size=size, flags=flags))
        entries.extend(row)
    if not result or not md5_seen:
        raise ValueError('missing partitions or verified MD5 trailer')
    ordered = sorted(result, key=lambda x: x['offset'])
    if any(a['offset']+a['size'] > b['offset'] for a,b in zip(ordered,ordered[1:])):
        raise ValueError('overlapping partitions')
    return result


def make_table(size=0xFF0000, cache=False):
    if size not in (0x100000, 0xEF0000, 0xFF0000):
        raise ValueError('unsupported factory size')
    if cache and size > 0xEF0000:
        raise ValueError('cache overlaps maximum factory')
    rows = [(1,2,0x9000,0x6000,'nvs'), (1,1,0xf000,0x1000,'phy_init'),
            (0,0,APP,size,'factory')]
    if cache:
        rows.append((1,0x82,0xF00000,0x100000,'cache'))
    data = b''.join(struct.pack('<HBBII16sI',0x50aa,t,s,o,n,label.encode(),0) for t,s,o,n,label in rows)
    return data+b'\xeb\xeb'+b'\xff'*14+hashlib.md5(data).digest()+b'\xff'*(0x1000-len(data)-32)


def plan(snapshot, image, table=None, allow_archived_history=False):
    if len(snapshot) != FLASH:
        raise ValueError('migration requires a complete 16MiB snapshot, not the old 1.1MiB backup')
    old = partitions(snapshot)
    inspected = snapshot
    if allow_archived_history:
        if sha(snapshot) != 'b1894c9b384da3b7c9674d1f808c7f59fa22996c5f268d78eabe85be9c448269':
            raise ValueError('history authorization requires the exact verified backup')
        if sha(snapshot[0xC00000:]) != '90840a49befe92988d3305027ecba9e9b4c20a265409a7b7492a65f29705bc5f':
            raise ValueError('archived storage mismatch')
        inspected = snapshot[:0x110000]+b'\xff'*(FLASH-0x110000)
    table = make_table() if table is None else table
    if len(table) != 0x1000:
        raise ValueError('table must contain the full 4KiB sector')
    new = partitions(b'\xff'*TABLE+table)
    for name in ('nvs','phy_init'):
        before = [x for x in old if x['name'] == name]
        after = [x for x in new if x['name'] == name]
        if len(before) != 1 or before != after:
            raise ValueError(name+' must retain its exact address, size and flags')
    apps = [x for x in new if x['type']==0]
    if len(apps)!=1 or apps[0]['subtype']!=0 or apps[0]['offset']!=APP:
        raise ValueError('requires exactly one factory at 0x10000')
    if not image or image[0]!=0xe9 or len(image)>apps[0]['size']:
        raise ValueError('invalid/oversize application')
    if snapshot[APP]!=0xe9:
        raise ValueError('no existing application to roll back')
    old_apps = [x for x in old if x['type']==0]
    if len(old_apps)!=1 or old_apps[0]['subtype']!=0 or old_apps[0]['offset']!=APP:
        raise ValueError('unrecognized existing application layout')
    # An enlarged factory/cache must not silently claim another partition or
    # non-erased, unpartitioned bytes. Historical data requires human review.
    for entry in old:
        overlaps = any(p['offset'] < entry['offset']+entry['size'] and
                       entry['offset'] < p['offset']+p['size'] for p in new)
        if entry not in new and entry != old_apps[0] and overlaps:
            raise ValueError('unresolved existing partition: '+entry['name'])
    for entry in new:
        start, stop = entry['offset'], entry['offset']+entry['size']
        for previous in sorted(old, key=lambda p:p['offset']):
            left, right = previous['offset'], previous['offset']+previous['size']
            if right <= start or left >= stop:
                continue
            if left > start and inspected[start:left] != b'\xff'*(left-start):
                raise ValueError('unrecognized Flash data at '+hex(start))
            start=max(start,right)
        if start < stop and inspected[start:stop] != b'\xff'*(stop-start):
            raise ValueError('unrecognized Flash data at '+hex(start))
    end = APP+((len(image)+4095)//4096)*4096
    return {'firmware_sha256':sha(image),'firmware_bytes':len(image),'backup_sha256':sha(snapshot),
            'table_sha256':sha(table),'old_partitions':old,'new_partitions':new,
            'writes': [{'offset':TABLE,'erase_end_exclusive':0x9000},
                       {'offset':APP,'erase_end_exclusive':end}],
            'bootloader_write':False,'nvs_write':False,'whole_flash_erase':False,
            'standalone_automatic_rollback':False}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=('inspect','plan','migrate'))
    ap.add_argument('--snapshot',type=Path)
    ap.add_argument('--allow-archived-history',action='store_true',help='explicit user retirement of exact verified historical data')
    ap.add_argument('--approved-table-sha')
    ap.add_argument('--restore-storage',type=Path,help='rollback only: exact archived 4MiB storage at 0xC00000')
    ap.add_argument('--image',type=Path)
    ap.add_argument('--table-sector',type=Path,help='optional verified historical 4KiB table for rollback')
    ap.add_argument('--apply',action='store_true',help='requires new user permission, interrupts the screen')
    ap.add_argument('--approved-sha')
    ap.add_argument('--expected-current-image',type=Path,help='verify current application bytes before any write')
    ap.add_argument('--backup-only',action='store_true',help='read and verify backup, then reset; never write Flash')
    ap.add_argument('--verified-snapshot',type=Path,help='existing full backup; reverified against hardware before any write')
    ap.add_argument('--port')
    ap.add_argument('--idf-python')
    ap.add_argument('--baud',type=int,choices=(57600,115200),default=57600)
    a=ap.parse_args()
    if a.action=='inspect':
        if not a.snapshot:ap.error('inspect requires snapshot')
        data=a.snapshot.read_bytes()
        print(json.dumps({'bytes':len(data),'sha256':sha(data),'full_flash':len(data)==FLASH,
                          'partitions':partitions(data)},indent=2));return
    if not a.image:ap.error('image is required')
    image=a.image.read_bytes();table=a.table_sector.read_bytes() if a.table_sector else make_table()
    restored=a.restore_storage.read_bytes() if a.restore_storage else None
    if restored is not None:
        if len(restored)!=0x400000 or sha(restored)!='90840a49befe92988d3305027ecba9e9b4c20a265409a7b7492a65f29705bc5f':
            raise ValueError('invalid archived Storage')
        if any(x['type']==0 and x['offset']+x['size']>0xC00000 for x in partitions(b'\xff'*TABLE+table)):
            raise ValueError('rollback Storage overlaps application')
    if not a.apply:
        if a.snapshot:print(json.dumps(plan(a.snapshot.read_bytes(),image,table,a.allow_archived_history),indent=2))
        else:print(json.dumps({'dry_run':True,'firmware_sha256':sha(image),'requires_verified_16MiB_backup':True,
                               'screen_interruption_requires_permission':True,'table_sha256':sha(table),'restore_storage_offset': '0xc00000' if restored is not None else None},indent=2))
        return
    if a.action!='migrate' or not a.port or not a.idf_python or (a.approved_sha!=sha(image) or a.approved_table_sha!=sha(table)):
        ap.error('apply requires migrate, port, pinned idf-python and exact approved-sha')
    os.umask(0o077)
    dest=ROOT/'.private/pose-v46'/('migration-'+str(time.time_ns()));dest.mkdir(parents=True,mode=0o700)
    def tool(args,first=False,reset=False):
        cmd=[a.idf_python,'-m','esptool','--chip','esp32s3','--port',a.port,'--baud',str(a.baud),
             '--before','default_reset' if first else 'no_reset','--after','hard_reset' if reset else 'no_reset',*args]
        r=subprocess.run(cmd,capture_output=True,text=True,timeout=240)
        with (dest/'serial.log').open('a') as f:f.write(r.stdout+r.stderr)
        r.check_returncode();return r.stdout+r.stderr
    identity=tool(['read_mac'],first=True)
    if not re.search(r'MAC:\s*'+re.escape(MAC),identity,re.I):raise ValueError('wrong physical screen')
    flash_id=tool(['flash_id'])
    if not re.search(r'Detected flash size:\s*16MB',flash_id,re.I):raise ValueError('16MiB flash not verified')
    security=tool(['get_security_info'])
    if not (re.search(r'Secure Boot:\s*Disabled',security,re.I)
            and re.search(r'Flash Encryption:\s*Disabled',security,re.I)):
        raise ValueError('secure/encrypted or unverifiable device; unsigned migration refused')
    def read_all(name):
        chunks=[]
        for off in range(0,FLASH,0x10000):
            p=dest/(name+'.'+format(off,'08x')+'.chunk')
            for retry in range(3):
                try:
                    tool(['read_flash',hex(off),'0x10000',str(p)])
                    chunk=p.read_bytes()
                    if len(chunk)!=0x10000:raise ValueError('short read')
                    break
                except (subprocess.CalledProcessError,ValueError):
                    if retry==2:raise
            chunks.append(chunk)
            print(name,hex(off),flush=True)
        data=b''.join(chunks);(dest/name).write_bytes(data);return data
    if a.verified_snapshot:
        before=a.verified_snapshot.read_bytes()
        if len(before)!=FLASH:raise ValueError('incomplete supplied backup')
        (dest/'before-16MiB.bin').write_bytes(before)
    else:
        before=read_all('before-16MiB.bin')
    if a.backup_only:
        tool(['verify_flash','0x0',str(dest/'before-16MiB.bin')])
        (dest/'backup.json').write_text(json.dumps({'status':'VERIFIED_BACKUP_ONLY',
            'bytes':len(before),'sha256':sha(before),'partitions':partitions(before)},indent=2)+'\n')
        tool(['read_mac'],reset=True)
        return
    if a.expected_current_image:
        expected=a.expected_current_image.read_bytes()
        if not expected or before[APP:APP+len(expected)] != expected:
            raise ValueError('current application differs from verified rollback image')
    info=plan(before,image,table,a.allow_archived_history)
    # Independently verify the complete backup against hardware BEFORE writing.
    tool(['verify_flash','0x0',str(dest/'before-16MiB.bin')])
    old_app=next(x for x in info['old_partitions'] if x['type']==0 and x['subtype']==0)
    (dest/'rollback-table-sector.bin').write_bytes(before[TABLE:0x9000])
    (dest/'rollback-factory.bin').write_bytes(before[APP:APP+old_app['size']])
    (dest/'partition-sector.bin').write_bytes(table)
    (dest/'approved-app.bin').write_bytes(image)
    (dest/'prewrite.json').write_text(json.dumps(info,indent=2)+'\n')
    # No bootloader, NVS or PHY address is ever passed to write_flash.
    tool(['write_flash','0x8000',str(dest/'partition-sector.bin'),'0x10000',str(dest/'approved-app.bin')])
    if restored is not None:
        (dest/'restore-storage.bin').write_bytes(restored)
        tool(['write_flash','0xc00000',str(dest/'restore-storage.bin')])
        tool(['verify_flash','0xc00000',str(dest/'restore-storage.bin')])
    tool(['verify_flash','0x8000',str(dest/'partition-sector.bin'),'0x10000',str(dest/'approved-app.bin')])
    after=read_all('after-16MiB.bin')
    end=info['writes'][1]['erase_end_exclusive']
    expected=bytearray(before);expected[TABLE:0x9000]=table
    expected[APP:end]=after[APP:end]  # app+erase padding checked separately
    if restored is not None:expected[0xC00000:]=restored
    protected=bytes(expected)==after
    info.update(protected_equal=protected,application_equal=after[APP:APP+len(image)]==image,
                table_equal=after[TABLE:0x9000]==table,private_backup=str(dest/'before-16MiB.bin'))
    info['status']='PASS' if all(info[k] for k in ('protected_equal','application_equal','table_equal')) else 'FAIL'
    (dest/'result.json').write_text(json.dumps(info,indent=2)+'\n');print(json.dumps(info,indent=2))
    if info['status']!='PASS':raise ValueError('readback mismatch; retain backup, do not continue')
    tool(['read_mac'],reset=True)


if __name__=='__main__':main()
