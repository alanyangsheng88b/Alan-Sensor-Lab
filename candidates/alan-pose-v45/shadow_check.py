#!/usr/bin/env python3
"""Bounded RDK before/during/after check. No control socket or production changes."""
import argparse
import json
from pathlib import Path
import shlex

from release import ROOT, bundle, ssh


MONITOR = r'''
import json,os,pathlib,subprocess,time,urllib.request
phase=PHASE
base=pathlib.Path(DEST)
data=base/'shadow'/RUN
data.mkdir(parents=True,exist_ok=True,mode=0o700)
def status():
    t=time.monotonic()
    with urllib.request.urlopen('http://127.0.0.1:8080/status',timeout=1) as r:s=json.load(r)
    s['http_ms']=(time.monotonic()-t)*1000
    return s
def unit():
    text=subprocess.check_output(['systemctl','show','digua-yolo.service','-p','MainPID','-p','NRestarts','-p','ActiveState']).decode()
    return dict(line.split('=',1) for line in text.splitlines() if '=' in line)
def proc(pid):
    try:
        p=pathlib.Path('/proc')/str(pid)
        stat=(p/'stat').read_text().rsplit(')',1)[1].split()
        ticks=int(stat[11])+int(stat[12])
        rss=next(int(x.split()[1]) for x in (p/'status').read_text().splitlines() if x.startswith('VmRSS:'))
        return {'ticks':ticks,'rss_kib':rss}
    except (OSError,ValueError,StopIteration):return None
before=unit()
pid=int(before['MainPID'])
current=str(pathlib.Path('/home/sunrise/digua-yolo-wireless/current').resolve())
child=None;log=None
if phase=='during':
    log=(data/'console.log').open('wb')
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
    child=subprocess.Popen(['python3',str(base/'rdk/service.py'),'--database',str(data/'candidate.sqlite3'),'--evidence',str(data/'report.json'),'--seconds','40','--model',str(base/'models/osnet_x0_25_msmt17.onnx')],env=env,stdout=log,stderr=log)
seconds=45 if child else 20
rows=[];start=time.monotonic();errors=[]
try:
    while time.monotonic()-start<seconds:
        t=time.monotonic()
        try:
            s=status();w=s.get('wireless',{})
            rows.append({'elapsed_s':t-start,'frames':s.get('frames'),'fps':s.get('fps'),'bpu_ms':s.get('bpu_ms'),'processing_ms':s.get('processing_ms'),'http_ms':s['http_ms'],'model':s.get('model'),'error':s.get('error'),'ack_online':w.get('esp_online'),'ack_seq':w.get('last_ack_seq'),'pose_packets':w.get('pose',{}).get('packets'),'people':w.get('people'),'production_process':proc(pid),'sidecar_process':proc(child.pid) if child else None})
        except Exception as e:errors.append(type(e).__name__+': '+str(e))
        time.sleep(max(0,.5-(time.monotonic()-t)))
    if child:child.wait(timeout=5)
finally:
    if child and child.poll() is None:
        child.terminate()
        try:child.wait(timeout=3)
        except subprocess.TimeoutExpired:child.kill();child.wait(timeout=3)
    if log:log.close()
out={'phase':phase,'elapsed_s':time.monotonic()-start,'rows':rows,'errors':errors,'current_before':current,'current_after':str(pathlib.Path('/home/sunrise/digua-yolo-wireless/current').resolve()),'unit_before':before,'unit_after':unit(),'sidecar_exit':child.returncode if child else None,'clock_ticks':os.sysconf('SC_CLK_TCK'),'control_socket_enabled':False}
if child:
    report=data/'report.json'
    out['sidecar_report']=json.loads(report.read_text()) if report.exists() else None
    if child.returncode!=0:out['sidecar_stderr']=(data/'console.log').read_text()[-4000:]
print(json.dumps(out,ensure_ascii=False,indent=2))
'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--output', default=str(ROOT/'validation/2026-10-30-pose-v46/shadow'))
    ap.add_argument('--phase', choices=('stage', 'before', 'during', 'after'), required=True)
    a = ap.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    release, hashes, archive = bundle()
    dest = '/home/sunrise/digua-pose-v46/releases/'+release
    if a.phase == 'stage':
        q = shlex.quote(dest)
        script = ('set -eu\numask 077\nmkdir -p /home/sunrise/digua-pose-v46/releases\n'
                  f'if [ ! -d {q} ]; then mkdir {q}; tar -xzf - -C {q}; fi\n'
                  f'cd {q}\nsha256sum -c SHA256SUMS\n'
                  'OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 nice -n 10 python3 models/verify_model.py models/osnet_x0_25_msmt17.onnx\n')
        result = ssh(script, archive, timeout=30)
        (out/'stage-and-model.log').write_bytes(result.stdout+result.stderr)
        result.check_returncode()
        text = result.stdout.decode()
        model = json.loads(text[text.index('{'):])
        (out/'model-rdk-forward.json').write_text(json.dumps(model, indent=2)+'\n')
        (out/'release.json').write_text(json.dumps({'candidate': dest, 'files': hashes, 'status': 'STAGED_NOT_ACTIVE', 'esp_written': False, 'production_changed': False}, indent=2)+'\n')
        print('STAGED_NOT_ACTIVE', dest, 'model forward PASS', flush=True)
        return
    release_record = json.loads((out/'release.json').read_text())
    if release_record['candidate'] != dest:
        ap.error('source changed since staging; rerun --phase stage')
    code = MONITOR.replace('PHASE', repr(a.phase)).replace('DEST', repr(dest)).replace('RUN', repr(out.name))
    result = ssh('umask 077\npython3 -c '+shlex.quote(code), timeout=58 if a.phase == 'during' else 30)
    (out/(a.phase+'.stderr.log')).write_bytes(result.stderr)
    if result.stdout:
        (out/(a.phase+'.json')).write_bytes(result.stdout)
    result.check_returncode()
    report = json.loads(result.stdout)
    summary = {'phase': a.phase, 'rows': len(report['rows']), 'errors': report['errors'],
               'current_unchanged': report['current_before'] == report['current_after'],
               'unit_before': report['unit_before'], 'unit_after': report['unit_after'],
               'sidecar_exit': report['sidecar_exit']}
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
