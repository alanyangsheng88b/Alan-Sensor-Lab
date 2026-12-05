#!/usr/bin/env python3
"""Board-side bounded ROS perception test; no camera device or actuator access."""
import argparse, array, json, os, signal, subprocess, time, urllib.request
from pathlib import Path
import cv2, numpy as np
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from ai_msgs.msg import PerceptionTargets
from rosidl_runtime_py.convert import message_to_ordereddict
p=argparse.ArgumentParser(); p.add_argument('--frames',type=int,default=60); p.add_argument('--url',default='http://127.0.0.1:8080/raw.jpg'); p.add_argument('--output',default='/tmp/tros-audit'); p.add_argument('--fixture'); a=p.parse_args()
os.environ['ROS_DOMAIN_ID']='88'; os.environ['ROS_LOCALHOST_ONLY']='1'
out=Path(a.output); out.mkdir(parents=True,exist_ok=True)
rclpy.init(); node=Node('audit_probe'); pub=node.create_publisher(Image,'/audit/image',10)
records=[]; images={}; starts={}; procs=[]; handles=[]
def callback(topic):
 def cb(msg):
  now=time.monotonic(); key=msg.header.frame_id
  item={'topic':topic,'received':now,'latency_ms':(now-starts[key])*1000 if key in starts else None,'message':message_to_ordereddict(msg)}
  records.append(item)
  if topic=='body' and msg.targets and key in images:
   im=images[key].copy()
   for t in msg.targets:
    for roi in t.rois:
     r=roi.rect; cv2.rectangle(im,(r.x_offset,r.y_offset),(r.x_offset+r.width,r.y_offset+r.height),(0,255,0),2); cv2.putText(im,f'{roi.type} #{t.track_id} {roi.confidence:.2f}',(r.x_offset,max(18,r.y_offset)),0,.5,(0,255,0),1)
   cv2.imwrite(str(out/'body-detected.jpg'),im)
 return cb
subs=[node.create_subscription(PerceptionTargets,'/audit/'+t,callback(t),10) for t in ['body','hand','gesture']]
from gesture_adapter import filter_native_hand_input
relay_pub=node.create_publisher(PerceptionTargets,'/audit/body',10)
relay_sub=node.create_subscription(PerceptionTargets,'/audit/body_native',lambda msg:relay_pub.publish(filter_native_hand_input(msg)),10)
commands=[('body','mono2d_body_detection',['-p','is_shared_mem_sub:=0','-p','ros_img_topic_name:=/audit/image','-p','ai_msg_pub_topic_name:=/audit/body_native']),('hand','hand_lmk_detection',['-p','is_shared_mem_sub:=0','-p','feed_type:=0','-p','ai_msg_sub_topic_name:=/audit/body','-p','ai_msg_pub_topic_name:=/audit/hand','-r','/image_raw:=/audit/image']),('gesture','hand_gesture_detection',['-p','ai_msg_sub_topic_name:=/audit/hand','-p','ai_msg_pub_topic_name:=/audit/gesture'])]
try:
 for name,pkg,args in commands:
  d='/opt/tros/humble/lib/'+pkg; h=open(out/(name+'.log'),'w'); handles.append(h)
  procs.append(subprocess.Popen([d+'/'+pkg,'--ros-args']+args,cwd=d,stdout=h,stderr=subprocess.STDOUT,start_new_session=True))
 for _ in range(30): rclpy.spin_once(node,timeout_sec=.1)
 for i in range(a.frames):
  if a.fixture: im=cv2.imread(a.fixture)
  else: im=cv2.imdecode(np.frombuffer(urllib.request.urlopen(a.url,timeout=4).read(),np.uint8),1)
  im=cv2.resize(im,(960,544)); key=str(i); images[key]=im; cv2.imwrite(str(out/'input.jpg'),im)
  if i%5==0: cv2.imwrite(str(out/f'input-{i:04d}.jpg'),im)
  yuv=cv2.cvtColor(im,cv2.COLOR_BGR2YUV_I420).reshape(-1); n=960*544; uv=np.empty(n//2,np.uint8); uv[0::2]=yuv[n:n+n//4]; uv[1::2]=yuv[n+n//4:]; nv12=np.concatenate((yuv[:n],uv))
  msg=Image(); msg.header.stamp=node.get_clock().now().to_msg(); msg.header.frame_id=key; msg.height=544; msg.width=960; msg.encoding='nv12'; msg.step=960; msg.data=array.array("B",nv12.tobytes()); starts[key]=time.monotonic(); pub.publish(msg)
  until=time.monotonic()+.15
  while time.monotonic()<until: rclpy.spin_once(node,timeout_sec=.01)
 for _ in range(20): rclpy.spin_once(node,timeout_sec=.1)
finally:
 for proc in procs:
  if proc.poll() is None: os.killpg(proc.pid,signal.SIGINT)
 for proc in procs:
  try: proc.wait(timeout=5)
  except subprocess.TimeoutExpired: os.killpg(proc.pid,signal.SIGKILL); proc.wait()
 for h in handles: h.close()
 (out/'messages.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))
 summary={'input_frames':a.frames,'source':a.fixture or a.url,'notes':'Input deliberately paced; output FPS is not maximum model throughput. Perf values computed from start/end timestamps because installed time_ms_duration infer field is invalid. YOLOv5 service remains running.','topics':{}}
 for topic in ['body','hand','gesture']:
  rr=[r for r in records if r['topic']==topic]; lat=[r['latency_ms'] for r in rr if r['latency_ms'] is not None]; perfs={}; types={}; ids={}
  for r in rr:
   for t in r['message']['targets']:
    types[t['type']]=types.get(t['type'],0)+1; ids.setdefault(t['type'],set()).add(t['track_id'])
   for perf in r['message']['perfs']: 
    ss,ee=perf['stamp_start'],perf['stamp_end']
    if ss['sec'] and ee['sec']: perfs.setdefault(perf['type'],[]).append((ee['sec']-ss['sec'])*1000+(ee['nanosec']-ss['nanosec'])/1e6)
  summary['topics'][topic]={'received':len(rr),'observed_output_fps':(len(rr)-1)/(rr[-1]['received']-rr[0]['received']) if len(rr)>1 else None,'mean_pipeline_latency_ms':float(np.mean(lat)) if lat else None,'target_observations':types,'track_ids':{k:sorted(v) for k,v in ids.items()},'mean_perfs_ms':{k:float(np.mean(v)) for k,v in perfs.items()}}
 (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)); print(json.dumps(summary,ensure_ascii=False,indent=2)); node.destroy_node(); rclpy.shutdown()
