"""Gesture diagnostics: native confidence, ROI workaround and image scaling.

Input points: 21 full-image pixel (x,y) points in wrist/thumb/index/middle/ring/pinky
order, as Point(type='hand_kps').point in ai_msgs/Target. This does not replace BPU.
"""
import re,time
from pathlib import Path
NATIVE_NAMES={0:'Background',2:'ThumbUp',3:'Victory',4:'Mute',5:'Palm',11:'Okay',12:'ThumbLeft',13:'ThumbRight',14:'Awesome'}
HAND_EDGES=[(0,1),(1,2),(2,3),(3,4),(0,5),(5,6),(6,7),(7,8),(0,9),(9,10),(10,11),(11,12),(0,13),(13,14),(14,15),(15,16),(0,17),(17,18),(18,19),(19,20),(5,9),(9,13),(13,17)]
LOG_PATTERN=re.compile(r'\[([0-9.]+)\] \[post process\]: track_id: (\d+), act val: (-?\d+), score: ([\deE.+-]+), threshold: ([\deE.+-]+), max_group_index: (-?\d+), max_group_score: ([\deE.+-]+)')
def native_log_results(path,max_age=2.0):
 """Read a bounded tail. Scores are true native model probabilities absent in ROS.

 Timestamps are board CLOCK_REALTIME. Call on board, not a differently clocked Mac.
 A result older than max_age is omitted. Does not claim exact frame correlation.
 """
 p=Path(path)
 try:
  with p.open('rb') as f:f.seek(max(0,p.stat().st_size-65536));txt=f.read().decode(errors='replace')
 except OSError:return {}
 found={}
 for m in LOG_PATTERN.finditer(txt):
  ts,tid,val,score,threshold,raw,raw_score=m.groups();ts=float(ts)
  age=time.time()-ts
  if age>max_age or age<-.1:continue
  v=int(val);found[int(tid)]={'source':'native_bpu_log','value':v,'label':NATIVE_NAMES.get(v,'Unknown'),'confidence':float(score),'raw_group':int(raw),'raw_group_probability':float(raw_score),'threshold':float(threshold),'stamp':ts,'exact_frame_match':False}
 return found


def prepare_gesture_frame(image,scale=.65):
 """Shrink image into 960x544 canvas; avoid handLMKs resizer max<255 pixels.

 Return (canvas, transform). Box/keypoint display on original source must undo
 x=(canvas_x-offset_x)/scale_x, y=(canvas_y-offset_y)/scale_y. The image sent to
 body and hand nodes must be the SAME canvas, same timestamp, NV12. Shrinking
 does not fix a partially out-of-frame hand or a hand that is still too large.
 """
 import cv2,numpy as np
 h,w=image.shape[:2]; nw=int(960*scale)//2*2;nh=int(544*scale)//2*2
 canvas=np.zeros((544,960,3),np.uint8);ox=(960-nw)//2;oy=(544-nh)//2
 canvas[oy:oy+nh,ox:ox+nw]=cv2.resize(image,(nw,nh))
 return canvas,{'scale_x':nw/w,'scale_y':nh/h,'offset_x':ox,'offset_y':oy,'source_width':w,'source_height':h}

def roi_accepted_by_native(roi,width=960,height=544):
 """Exact handLMKs default NormalizeRoi rule, integer truncation/alignment."""
 x,y,w,h=map(int,roi);cx=x+w/2;cy=y+h/2
 left=max(0,int(cx-w*1.25/2));right=min(width,int(cx+w*1.25/2));top=max(0,int(cy-h*1.25/2));bottom=min(height,int(cy+h*1.25/2))
 left+=left%2;top+=top%2;right-=1 if right%2==0 else 0;bottom-=1 if bottom%2==0 else 0
 return max(right-left,bottom-top)<255 and min(right-left,bottom-top)>16

def filter_native_hand_input(message,width=960,height=544):
 """Return ROS message copy with invalid hand ROIs removed before native hand node.

 This works around native hand_roi_idx not advancing after filtered first hand.
 Publish only to hand node's separate input topic; keep original body result for UI.
 Body/head/face outputs retained, no coordinates/IDs changed. No model threshold change.
 """
 import copy
 out=copy.deepcopy(message)
 for target in out.targets:
  target.rois=[r for r in target.rois if r.type!='hand' or roi_accepted_by_native((r.rect.x_offset,r.rect.y_offset,r.rect.width,r.rect.height),width,height)]
 return out

# First 17 body points are confirmed by installed official websocket config.js.
# Official TROS index diagram locates 17/18 at left/right palms.
# The standardized body channel exports COCO17; palms/fingers belong to hand21.
BODY_NAMES_17=["nose","leftEye","rightEye","leftEar","rightEar","leftShoulder","rightShoulder","leftElbow","rightElbow","leftWrist","rightWrist","leftHip","rightHip","leftKnee","rightKnee","leftAnkle","rightAnkle"]
BODY_EDGES_17=[(0,1),(0,2),(1,3),(2,4),(5,6),(5,7),(7,9),(6,8),(8,10),(5,11),(6,12),(11,12),(11,13),(13,15),(12,14),(14,16)]
