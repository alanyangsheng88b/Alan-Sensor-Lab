#!/usr/bin/env python3
"""Read-only 60-second live regression; never starts/stops services."""
import json
from pathlib import Path
import shlex
from release import ROOT, ssh

CODE = r'''
import json,os,pathlib,subprocess,time,urllib.request
def unit(name):
 return dict(x.split('=',1) for x in subprocess.check_output(['systemctl','show',name,'-p','MainPID','-p','NRestarts','-p','ActiveState','-p','UnitFileState']).decode().splitlines())
def proc(pid):
 try:
  p=pathlib.Path('/proc')/str(pid);v=(p/'stat').read_text().rsplit(')',1)[1].split()
  return {'ticks':int(v[11])+int(v[12]),'rss_kib':next(int(x.split()[1]) for x in (p/'status').read_text().splitlines() if x.startswith('VmRSS:'))}
 except (OSError,ValueError,StopIteration):return None
before={n:unit(n) for n in ('digua-yolo.service','digua-pose-v45.service')}
rows=[];errors=[];start=time.monotonic()
for i in range(60):
 t=time.monotonic()
 try:
  s=json.load(urllib.request.urlopen('http://127.0.0.1:8080/status',timeout=2));w=s['wireless']
  row={k:s.get(k) for k in ('fps','frames','processing_ms','bpu_ms','model')}
  row.update(elapsed_s=t-start,ack_online=w.get('esp_online'),ack_seq=w.get('last_ack_seq'),people=w.get('people'),pose_packets=w.get('pose',{}).get('packets'),processes={n:proc(v['MainPID']) for n,v in before.items()});rows.append(row)
 except Exception as e:errors.append(type(e).__name__+': '+str(e))
 time.sleep(max(0,1-(time.monotonic()-t)))
print(json.dumps({'rows':rows,'errors':errors,'unit_before':before,'unit_after':{n:unit(n) for n in before},'clock_ticks':os.sysconf('SC_CLK_TCK'),'current':str(pathlib.Path('/home/sunrise/digua-yolo-wireless/current').resolve())}))
'''

if __name__ == '__main__':
    r = ssh('python3 -c '+shlex.quote(CODE), timeout=70)
    r.check_returncode()
    result = json.loads(r.stdout)
    out = ROOT/'validation/2026-10-29-pose-v45-rc2'
    out.mkdir(exist_ok=True)
    (out/'stability.json').write_bytes(r.stdout)
    rows = result['rows']
    summary = {'samples':len(rows), 'ack_online_samples':sum(x['ack_online'] is True for x in rows),
               'fps_mean':sum(x['fps'] for x in rows)/len(rows) if rows else None,
               'errors':result['errors'],'unit_before':result['unit_before'],'unit_after':result['unit_after']}
    for name in result['unit_before']:
        available=[x for x in rows if x['processes'].get(name)]
        if len(available)>1:
            a,b=available[0],available[-1]
            summary[name]={'cpu_percent_one_core':100*(b['processes'][name]['ticks']-a['processes'][name]['ticks'])/result['clock_ticks']/(b['elapsed_s']-a['elapsed_s']),
                           'peak_rss_kib':max(x['processes'][name]['rss_kib'] for x in available)}
    (out/'stability-summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2))
