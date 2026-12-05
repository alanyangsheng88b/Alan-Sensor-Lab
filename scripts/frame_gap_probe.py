"""Linux inotify observer for actual unique-frame publication intervals."""
import argparse,ctypes,os,select,struct,json,time
from pathlib import Path

def main():
 p=argparse.ArgumentParser();p.add_argument('--directory',type=Path,required=True);p.add_argument('--seconds',type=float,default=1800);a=p.parse_args()
 lib=ctypes.CDLL(None,use_errno=True);fd=lib.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
 if fd<0:raise OSError(ctypes.get_errno(),'inotify_init1')
 deadline=time.monotonic()+15
 while not a.directory.exists() and time.monotonic()<deadline:time.sleep(.2)
 wd=lib.inotify_add_watch(fd,os.fsencode(a.directory),0x80)
 if wd<0:os.close(fd);raise OSError(ctypes.get_errno(),'inotify_add_watch')
 start=time.monotonic();previous=None;last_count=None;gaps=[];missed=0;overflows=0;bpu=[];costs=[];hand_frames=0;frames=0
 try:
  while time.monotonic()-start<a.seconds:
   ready,_,_=select.select([fd],[],[],min(1,max(0,a.seconds-(time.monotonic()-start))))
   if not ready:continue
   blob=os.read(fd,65536);off=0;changed=False
   while off<len(blob):
    _,mask,_,n=struct.unpack_from('iIII',blob,off);name=blob[off+16:off+16+n].rstrip(b'\0');off+=16+n
    if mask&0x4000:overflows+=1
    if name==b'latest.json':changed=True
   if not changed:continue
   try:m=json.loads((a.directory/'latest.json').read_text())
   except (OSError,ValueError):continue
   stamp=m.get('published_monotonic');count=m.get('frame_count')
   if count==last_count or not isinstance(stamp,(int,float)):continue
   if previous is not None and stamp>previous:gaps.append(stamp-previous)
   if last_count is not None:missed+=max(0,count-last_count-1)
   previous=stamp;last_count=count;frames+=1;hand_frames+=bool(m.get('hands'))
   if isinstance(m.get('inference_ms'),(int,float)):bpu.append(m['inference_ms'])
   if isinstance(m.get('pipeline_ms'),(int,float)):costs.append(m['pipeline_ms'])
 finally:
  os.close(fd)
  sorted_gaps=sorted(gaps)
  result={'elapsed_s':time.monotonic()-start,'unique_frame_updates':frames,'inotify_overflows':overflows,'missed_frame_updates':missed,'hand_present_frames':hand_frames,'max_observed_unique_frame_gap_s':max(gaps) if gaps else None,'p95_observed_unique_frame_gap_s':sorted_gaps[int((len(sorted_gaps)-1)*.95)] if gaps else None,'bpu_ms_mean':sum(bpu)/len(bpu) if bpu else None,'pipeline_ms_mean':sum(costs)/len(costs) if costs else None,'limitation':'observer may coalesce file events; missing updates explicitly counted'}
  (a.directory/'frame-gap-report.json').write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
