#!/usr/bin/env python3
"""Select verified historical applications. Default only prints a restore plan."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from storage import make_table, sha

BASE=Path(__file__).resolve().parent
ROOT=BASE.parents[1]
VERSIONS={
    'v3-restored':{
        'image':'.private/pose-v45/rollback-v3-current-20261029.bin',
        'sha256':'446ee3e17dbd7a3f0d3731d66c8762cf5de3474cd3262d651fbd4871b2a3a736',
        'factory_bytes':0x100000,
        'source_tag':None,
        'features':'已验证回滚的完整V3 factory应用；仅人体17+掌心2，无V4命名教学界面'},
    'v4.5-rc2':{
        'image':'.private/pose-v45/alan-pose-v45-ee65def8f038.bin',
        'sha256':'ee65def8f038f2471172d6767cc15f629d753d3ffe42d86c442112f9034d967a',
        'factory_bytes':0x100000,
        'source_tag':'alan-pose-v4.5-rc2-source',
        'features':'横竖屏、本地镜像、有限拼音、OSNet与场景DTW；旧控制超时缺陷保留'},
}


def catalog():
    result=dict(VERSIONS)
    p=ROOT/'validation/2026-10-30-pose-v46/firmware-candidate.json'
    if p.exists():
        d=json.loads(p.read_text())
        result['v4.6-rc1']={'image':d['private_application'],'sha256':d['artifacts']['space_groove.bin']['sha256'],
                            'factory_bytes':0xFF0000,'source_tag':'alan-pose-v4.6-rc1',
                            'features':'SD中文字库/完整拼音、可靠异步命令、学习改进、红色头圈；未刷写候选'}
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=('list','restore'))
    ap.add_argument('--version')
    ap.add_argument('--apply',action='store_true')
    ap.add_argument('--approved-sha')
    ap.add_argument('--port')
    ap.add_argument('--idf-python')
    ap.add_argument('--restore-storage',type=Path)
    a=ap.parse_args();items=catalog()
    if a.action=='list':print(json.dumps(items,ensure_ascii=False,indent=2));return
    if a.version not in items:ap.error('choose a catalogued version')
    item=items[a.version];image=ROOT/item['image'];data=image.read_bytes()
    if hashlib.sha256(data).hexdigest()!=item['sha256']:raise ValueError('historical image hash mismatch')
    if not data or data[0]!=0xe9:raise ValueError('invalid application image')
    print(json.dumps(dict(item,version=a.version,dry_run=not a.apply,
                          device_automatic_rollback=False,rdk_service_changed=False,restore_storage=str(a.restore_storage) if a.restore_storage else None,
                          requires_new_user_authorization=True),ensure_ascii=False,indent=2),flush=True)
    if not a.apply:return
    if a.approved_sha!=item['sha256'] or not a.port or not a.idf_python:
        ap.error('apply requires new permission, exact approved-sha, port and pinned idf-python')
    # Historical table contains no private data. Never restore old NVS or bootloader.
    private=ROOT/'.private/pose-v46';private.mkdir(exist_ok=True,mode=0o700)
    table=private/('table-'+a.version+'.bin')
    table.write_bytes(make_table(item['factory_bytes'],cache=item['factory_bytes']==0xEF0000));table.chmod(0o600)
    subprocess.run([sys.executable,str(BASE/'storage.py'),'migrate','--apply','--image',str(image),
                    '--table-sector',str(table),'--approved-table-sha',sha(table.read_bytes()),'--approved-sha',a.approved_sha,
                    '--port',a.port,'--idf-python',a.idf_python,*(['--restore-storage',str(a.restore_storage)] if a.restore_storage else [])],check=True)


if __name__=='__main__':main()
