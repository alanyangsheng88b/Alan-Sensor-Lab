"""Read-only runtime/pose audit and one installed-model microbenchmark, no image retention."""
import json
from pathlib import Path
from remote import ssh

CODE=r'''
import collections,hashlib,json,os,pathlib,resource,statistics,sys,time,urllib.request
import numpy as np,cv2
root=pathlib.Path('/home/sunrise/digua-yolo-wireless/current').resolve();sys.path.insert(0,str(root))
def get(path,binary=False):
 with urllib.request.urlopen('http://127.0.0.1:8080'+path,timeout=3) as r:
  b=r.read(2097152)
  return b if binary else json.loads(b)
def proc():
 r=resource.getrusage(resource.RUSAGE_SELF)
 return dict(cpu_user_s=r.ru_utime,cpu_system_s=r.ru_stime,max_rss_kib=r.ru_maxrss)
def stage(seconds,detector=None):
 start=time.monotonic();first=get('/status');rows=[];ids=collections.Counter();keypoints=collections.Counter();conf=[];object_counts=collections.Counter();inference=[];last=None;switches=0
 cpu=proc()
 while time.monotonic()-start<seconds:
  cycle=time.monotonic();i=get('/interaction');s=get('/status')
  row=dict(mono=cycle,unix=time.time(),frame=s['frames'],fps=s['fps'],bpu_ms=s['bpu_ms'],processing_ms=s['processing_ms'],esp_online=s['wireless']['esp_online'],ack_seq=s['wireless'].get('last_ack_seq'),ack_frame=s['wireless'].get('rdk_frame'),sent_seq=s['wireless'].get('last_sent_seq'),model=s['model'])
  current=tuple(sorted(p['track_id'] for p in i.get('persons',[])))
  if last is not None and current!=last:switches+=1
  last=current
  for p in i.get('persons',[]):
   ids[str(p['track_id'])]+=1;keypoints[str(len(p.get('keypoints',[])))]+=1
   conf.extend(float(x) for x in p.get('keypoint_confidence',[])[:17])
  if detector:
   t0=time.time();img=cv2.imdecode(np.frombuffer(get('/raw.jpg',True),np.uint8),1)
   if img is None:raise RuntimeError('raw decode failed')
   from camera_yolov5 import infer
   ds,bpu,total=infer(detector,img);inference.append(dict(unix=t0,bpu_ms=bpu,total_ms=total,classes=[d['name'] for d in ds]))
   object_counts.update(d['name'] for d in ds)
  rows.append(row);time.sleep(max(0,.5-(time.monotonic()-cycle)))
 end=get('/status');elapsed=time.monotonic()-start
 return dict(elapsed_s=elapsed,processed_frames=end['frames']-first['frames'],processed_fps=(end['frames']-first['frames'])/elapsed,
 samples=rows,track_id_sample_counts=ids,track_set_changes=switches,keypoint_lengths=keypoints,
 joint_confidence_mean=statistics.mean(conf) if conf else None,object_counts=object_counts,inferences=inference,cpu_before=cpu,cpu_after=proc(),
 identity_stability='NOT TESTED: no independent identity labels',pose='existing TROS already active; no new pose model')
out=dict(start_unix=time.time(),baseline=stage(12))
from camera_yolov5 import s,infer
path='/opt/hobot/model/x5/basic/yolov5s_672x672_nv12.bin';t=time.monotonic();model=s.dnn.load(path)[0]
out['yolov5_load_s']=time.monotonic()-t
out['yolov5_model']=dict(path=path,sha256=hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest(),inputs=[dict(shape=list(x.properties.shape),dtype=str(x.properties.dtype)) for x in model.inputs],outputs=[list(x.properties.shape) for x in model.outputs])
out['with_yolov5_2hz']=stage(12,model)
# Bounded throughput benchmark; raw frames remain in RAM only, TROS stays active.
rows=[];begin=time.monotonic()
for n in range(20):
 t=time.monotonic();im=cv2.imdecode(np.frombuffer(get('/raw.jpg',True),np.uint8),1);ds,bpu,total=infer(model,im)
 rows.append(dict(elapsed_s=time.monotonic()-t,bpu_ms=bpu,total_ms=total,classes=[x['name'] for x in ds]))
out['yolov5_concurrent_throughput']=dict(frames=len(rows),elapsed_s=time.monotonic()-begin,rows=rows,exclusive=False)
out['resources']=proc()
print('CAFE_JSON='+json.dumps(out))
'''

if __name__=='__main__':
    output=ssh(CODE,timeout=80)
    payload=output.split('CAFE_JSON=')[-1]
    data,consumed=json.JSONDecoder().raw_decode(payload)
    trailing=payload[consumed:]
    p=Path(__file__).resolve().parents[1]/'validation/2026-10-26-cafe-v2'
    (p/'model-probe.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    (p/'model-probe-console.txt').write_text(output.split('CAFE_JSON=')[0]+trailing)
    print(json.dumps({k:data[k] for k in ('yolov5_load_s','resources')},indent=2))
    for name in ('baseline','with_yolov5_2hz'):
        print(name,data[name]['processed_fps'],data[name]['object_counts'],data[name]['keypoint_lengths'])
