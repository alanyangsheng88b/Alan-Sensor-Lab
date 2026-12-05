#!/usr/bin/env python3
"""Reproducible same-input model benchmark; records real forward and postprocess."""
import argparse,gc,json,time,urllib.request
from pathlib import Path
import cv2,numpy as np
from ai_models import ModelSession,MODEL_OPTIONS

def main():
 p=argparse.ArgumentParser();p.add_argument('--frames',type=int,default=60);p.add_argument('--output',default='results/model-benchmark');a=p.parse_args();out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
 with urllib.request.urlopen('http://127.0.0.1:8080/raw.jpg',timeout=5) as r:data=r.read()
 (out/'c100-input.jpg').write_bytes(data)
 images={'kite':cv2.imread('/app/pydev_demo/07_yolov5_sample/kite.jpg'),'c100':cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)}
 results=[]
 for name in [k for k in MODEL_OPTIONS if k!='tros-body']:
  row={'model':name,'frames':a.frames,'concurrent_load':'original YOLOv5 live service remains running'}
  try:
   model=ModelSession(name);row['outputs']=model.shape_info;row['samples']={}
   for source,img in images.items():
    ds,bpu,total,annotated=model.predict(img);cv2.imwrite(str(out/f'{name}-{source}.jpg'),annotated);row['samples'][source]=ds
   for _ in range(5):model.predict(images['c100'])
   timings=[];start=time.perf_counter()
   for _ in range(a.frames):
    ds,bpu,total,annotated=model.predict(images['c100']);timings.append({'bpu_ms':bpu,'pre_infer_post_render_ms':total})
   elapsed=time.perf_counter()-start
   row.update(status='PASS',elapsed_s=elapsed,processing_fps=a.frames/elapsed,bpu_ms_mean=float(np.mean([x['bpu_ms'] for x in timings])),bpu_ms_p95=float(np.percentile([x['bpu_ms'] for x in timings],95)),pre_infer_post_render_ms_mean=float(np.mean([x['pre_infer_post_render_ms'] for x in timings])),timings=timings)
   del model;gc.collect()
  except Exception as e:row.update(status='FAIL',error=repr(e))
  results.append(row);(out/'summary.json').write_text(json.dumps(results,indent=2));print(json.dumps({k:v for k,v in row.items() if k not in ['samples','timings','outputs']}),flush=True)
if __name__=='__main__':main()
