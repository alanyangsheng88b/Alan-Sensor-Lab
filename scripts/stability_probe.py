"""Read-only bounded observer; does not control models, nodes or the camera."""
import argparse,json,time,urllib.request
from pathlib import Path

def main():
 p=argparse.ArgumentParser();p.add_argument('--worker-dir',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--seconds',type=float,default=1800);a=p.parse_args()
 if not 1<=a.seconds<=3600:p.error('seconds out of bounds')
 a.output.mkdir(parents=True,exist_ok=True);start=time.monotonic();last_frame=None;last_change=None;gaps=[];rows=0;errors=0
 with (a.output/'samples.jsonl').open('a') as log:
  while time.monotonic()-start<a.seconds:
   tick=time.monotonic();row={'elapsed_s':tick-start,'time':time.time()}
   try:
    with urllib.request.urlopen('http://127.0.0.1:8080/status',timeout=1) as r:s=json.load(r)
    w=s.get('wireless',{});row['production']={k:s.get(k) for k in ['model','fps','frames','capture_id','captured_monotonic','published_unix','processing_ms','bpu_ms','model_error']};row['wireless']={k:w.get(k) for k in ['esp_online','ack_age_s','last_ack_seq','acked']}
   except Exception as e:row['http_error']=type(e).__name__;errors+=1
   try:
    m=json.loads((a.worker_dir/'latest.json').read_text());h=json.loads((a.worker_dir/'health.json').read_text());row['shadow']={k:m.get(k) for k in ['updated_at','published_monotonic','frame_count','fps','pipeline_ms','inference_ms','result_source']};row['worker']=h
    frame=m.get('frame_count')
    if frame!=last_frame:
     if last_change is not None:gaps.append(tick-last_change)
     last_change=tick;last_frame=frame
    row['observed_output_age_s']=tick-last_change if last_change is not None else None
   except (OSError,ValueError) as e:row['shadow_error']=type(e).__name__;errors+=1
   log.write(json.dumps(row)+'\n');log.flush();rows+=1;time.sleep(max(0,2-(time.monotonic()-tick)))
 report={'elapsed_s':time.monotonic()-start,'samples':rows,'errors':errors,'max_observed_output_gap_s':max(gaps) if gaps else None,'sampling_interval_s':2,'last_frame':last_frame,'limitations':'gaps are 2s observer resolution, not exact per-frame intervals; no ESP transmission from shadow'}
 (a.output/'summary.json').write_text(json.dumps(report,indent=2)+'\n')
if __name__=='__main__':main()
