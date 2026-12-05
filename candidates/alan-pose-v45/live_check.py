#!/usr/bin/env python3
"""Bounded live-data functional smoke in a separate DB. No semantic ground truth."""
import argparse
import json
from pathlib import Path
import shlex
from release import ROOT, bundle, ssh

PROBE = r'''
import json,os,pathlib,sys,time,urllib.request
base=pathlib.Path(DEST);sys.path.insert(0,str(base/'rdk'))
import cv2
cv2.setNumThreads(1)
from service import Controller
from source import Source
from store import Store
os.umask(0o077)
os.nice(10)
directory=base/'shadow'/RUN;directory.mkdir(parents=True,exist_ok=True,mode=0o700)
store=Store(directory/('live-'+str(time.time_ns())+'.sqlite3'))
controller=Controller(store,str(base/'models/osnet_x0_25_msmt17.onnx'))
source=Source();sequence=0;last_reid=0.;target=None;frames=0;errors=[];results={}
def request(op,args={}):
    global sequence
    sequence+=1
    return controller.request('d4'*16,format(sequence,'032x'),{'op':op,'args':args})
def observe(seconds,reid=False):
    global target,last_reid,frames
    start=time.monotonic()
    while time.monotonic()-start<seconds:
        tick=time.monotonic()
        status,frame,meta=source.sample()
        if frame is not None:
            frames+=1;controller.stamp=tick
            visible={p['track_id'] for p in frame['people']}
            controller.people={tid:controller.people.get(tid,{'name':'#'+str(tid),'profile_id':None}) for tid in visible}
            controller.observe_frame(frame)
            if reid and tick-last_reid>.5:
                last_reid=tick
                crops=source.crops(meta)
                if target is None and crops:target=next(iter(sorted(set(crops)&visible)),None)
                if target is not None and target in crops and target in visible:
                    controller.people[target]=controller.reid.observe(target,crops[target],tick)
        time.sleep(max(0,.2-(time.monotonic()-tick)))
try:
    observe(3,reid=True)
    if target is not None:
        results['identity_enroll']=request('identity.name',{'track_id':target,'name':'_probe_'})
        if results['identity_enroll']['ok']:
            pid=results['identity_enroll']['result']['profile_id']
            results['identity_zero']=request('identity.reject',{'track_id':target})
            results['zero_kept_profile']=store.rows('SELECT COUNT(*) FROM profiles WHERE id=?',(pid,))[0][0]==1
            results['identity_feedback_rows']=store.rows('SELECT COUNT(*) FROM identity_feedback')[0][0]
            results['identity_rename']=request('identity.rename',{'profile_id':pid,'name':'_probe_2'})
            results['identity_delete']=request('identity.delete',{'profile_id':pid})
    else:results['identity_enroll']={'ok':False,'status':'no_stable_crop'}
    for i in (1,2):
        results['action_start_'+str(i)]=request('action.start',{'label':'_scene_probe_'})
        observe(3.4)
        results['action_stop_'+str(i)]=request('action.stop')
    observe(4.0)
    results['recognition']=dict(controller.action)
    results['action_negative']=request('action.reject')
    first=results['action_stop_1'].get('result',{})
    second=results['action_stop_2'].get('result',{})
    if 'version' in first and 'version' in second:
        results['rollback_first']=request('action.rollback',{'version':first['version']})
        results['rollback_first_sample_count']=len(controller.actions.active_samples())
        results['rollback_second']=request('action.rollback',{'version':second['version']})
        results['rollback_second_sample_count']=len(controller.actions.active_samples())
        results['invalidate_second']=request('action.invalidate',{'sample_id':second['sample_id']})
        results['restore_second']=request('action.rollback',{'version':second['version']})
except Exception as e:errors.append(type(e).__name__+': '+str(e))
finally:
    out={'scope':'real current camera features/keypoints with diagnostic labels; no human identity or action semantic ground truth','frames':frames,'database':str(store.path),'results':results,'errors':errors,'integrity':store.rows('PRAGMA integrity_check')[0][0],'profiles':store.rows('SELECT COUNT(*) FROM profiles')[0][0],'action_samples':store.rows('SELECT COUNT(*) FROM action_samples')[0][0],'action_feedback':store.rows('SELECT COUNT(*) FROM action_feedback')[0][0],'no_control_socket':True,'no_image_or_video_saved':True}
    store.close();print(json.dumps(out,ensure_ascii=False,indent=2))
'''


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--output',default=str(ROOT/'validation/2026-10-29-pose-v45-shadow'))
    a=ap.parse_args();out=Path(a.output)
    release,_,_=bundle()
    dest='/home/sunrise/digua-pose-v45/releases/'+release
    if json.loads((out/'release.json').read_text())['candidate']!=dest:
        ap.error('stage the exact candidate first')
    code=PROBE.replace('DEST',repr(dest)).replace('RUN',repr(out.name))
    r=ssh('umask 077\nOPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -c '+shlex.quote(code),timeout=35)
    (out/'live-functional.stderr.log').write_bytes(r.stderr)
    if r.stdout:(out/'live-functional.json').write_bytes(r.stdout)
    r.check_returncode()
    report=json.loads(r.stdout)
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
