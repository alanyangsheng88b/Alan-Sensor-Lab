#!/usr/bin/env python3
"""Candidate operations. No firmware write. Default is a reviewable dry run."""
import argparse,json,shlex,subprocess,sys,time,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'scripts'))
from runtime import ssh_options,target,PYTHON
EVIDENCE=ROOT/'validation/2026-10-27-pose-v3'

def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['start','stop','rollback','status']);p.add_argument('--apply',action='store_true');a=p.parse_args()
    plan=json.loads((EVIDENCE/'rdk-candidate.json').read_text())
    if a.action=='status':
        subprocess.run([str(PYTHON),str(ROOT/'scripts/launch.py'),'status','--json'],check=True);return
    if a.action=='stop':
        if not a.apply:print('DRY RUN: stop existing RDK detection and Mac preview; no firmware access');return
        subprocess.run([str(PYTHON),str(ROOT/'scripts/launch.py'),'stop'],check=True);return
    desired=plan['candidate_release'] if a.action=='start' else plan['previous_release']
    expected=plan['previous_release'] if a.action=='start' else plan['candidate_release']
    if not a.apply:
        print(json.dumps({'action':a.action,'expected_current':expected,'target':desired,'restart':'digua-yolo.service','flash_written':False},indent=2));return
    if a.action=='start':
        f=EVIDENCE/'flash-result.json'
        candidate=json.loads((EVIDENCE/'candidate.json').read_text())
        if candidate.get('version')!=3 or candidate.get('status')!='PASS':raise RuntimeError('只允许已验收的V3候选；旧版候选禁止刷写/启用。')
        if not f.exists():raise RuntimeError('尚无已批准烧录和读回校验记录；保留当前稳定服务。')
        flash=json.loads(f.read_text())
        if flash.get('status')!='PASS' or flash.get('sha256')!=candidate['sha256'] or flash.get('protected_regions')!='PASS':raise RuntimeError('候选固件读回/保护区校验未通过；不切换RDK。')
    base='/home/sunrise/digua-yolo-wireless'
    script='set -eu\nbase='+shlex.quote(base)+'\nexpected='+shlex.quote(expected)+'\ndesired='+shlex.quote(desired)+'''\ncurrent=$(readlink -f "$base/current")
if [ "$current" != "$expected" ] && [ "$current" != "$desired" ]; then echo 'Unexpected release; unchanged'; exit 2; fi
cd "$desired"
sha256sum -c SHA256SUMS
if [ "$current" != "$desired" ]; then
 test ! -e "$base/.pose-next"
 ln -s "$desired" "$base/.pose-next"
 mv -Tf "$base/.pose-next" "$base/current"
fi
sudo -n systemctl restart digua-yolo.service
systemctl is-active digua-yolo.service
'''
    r=subprocess.run(['ssh',*ssh_options(),'-o','BatchMode=yes',target(),'bash -c '+shlex.quote(script)],capture_output=True,text=True,timeout=30)
    print(r.stdout);print(r.stderr);r.check_returncode()
    subprocess.run([str(PYTHON),str(ROOT/'scripts/launch.py'),'start','--no-browser'],check=True)
    req=urllib.request.Request('http://127.0.0.1:8765/model?name=tros-body',method='POST')
    with urllib.request.urlopen(req,timeout=6) as resp:resp.read()
    print('RDK版本已切换；请以新帧、真实ACK及屏幕目视继续验收。ESP回滚须按README单独确认应用写入。')
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:print(str(e),file=sys.stderr);sys.exit(1)
