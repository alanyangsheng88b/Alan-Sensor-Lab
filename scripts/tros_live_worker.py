#!/usr/bin/env python3
"""Perception-only TROS bridge, pose rendering and native gesture diagnostics."""
import argparse,array,json,logging,os,signal,subprocess,threading,time,urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path
import cv2,numpy as np
from tros_health import spin_cycle, Inflight, ResultOrder
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from ai_msgs.msg import PerceptionTargets
from gesture_adapter import prepare_gesture_frame,filter_native_hand_input,native_log_results,NATIVE_NAMES
from pose_overlay import unpack_targets,restore_coordinates,extract,render

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',default=str(Path.home()/'digua-yolo/results/tros-live'));p.add_argument('--url',default='http://127.0.0.1:8080/raw.jpg');p.add_argument('--fps',type=float,default=10);p.add_argument('--gesture-scale',type=float,default=.65);p.add_argument('--domain',type=int,default=87);a=p.parse_args()
 if not .25<=a.gesture_scale<=1 or not 1<=a.fps<=15:p.error('invalid scale or frame rate')
 os.environ['ROS_DOMAIN_ID']=str(a.domain);os.environ['ROS_LOCALHOST_ONLY']='1'
 out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
 rclpy.init();node=Node('digua_tros_live');pub=node.create_publisher(Image,'/audit/image',2);filtered_pub=node.create_publisher(PerceptionTargets,'/audit/body',4)
 procs=[];handles=[];readers=[];images={};starts={};transforms={};pending_bodies={};emitted=set();count=0;first=time.monotonic();running=True;filtered_count=0;health_last=0.;overruns=0;inflight=Inflight();ordering=ResultOrder()
 logger=logging.getLogger('gesture_native');logger.setLevel(logging.INFO)
 rotating=RotatingFileHandler(out/'gesture.log',maxBytes=3_000_000,backupCount=2);logger.addHandler(rotating)
 def stop(*_):
  nonlocal running
  running=False
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
 def relay(msg):
  nonlocal filtered_count
  pending_bodies[msg.header.frame_id]=(msg,time.monotonic())
  before=sum(r.type=='hand' for t in msg.targets for r in t.rois)
  filtered=filter_native_hand_input(msg)
  filtered_count+=before-sum(r.type=='hand' for t in filtered.targets for r in t.rois)
  filtered_pub.publish(filtered)
 body_sub=node.create_subscription(PerceptionTargets,'/audit/body_native',relay,4)
 def cb(msg,result_source='gesture'):
  nonlocal count
  key=msg.header.frame_id
  pending_bodies.pop(key,None);inflight.completed(key)
  if key not in images or not ordering.accept(key,result_source):return
  emitted.add(key)
  if ordering.revision==0:count+=1
  now=time.monotonic();im=images[key]
  tr=transforms[key];raw=restore_coordinates(unpack_targets(msg.targets),{'sx':tr['scale_x'],'sy':tr['scale_y'],'ox':tr['offset_x'],'oy':tr['offset_y'],'width':tr['source_width'],'height':tr['source_height']})
  people,hands=extract(raw);native=native_log_results(out/'gesture.log',max_age=.8)
  for hand in hands:
   value=hand['native_value'];hand['native_label']=NATIVE_NAMES.get(value,'Unavailable');hand['label']=NATIVE_NAMES.get(value,'Unknown') if value not in [None,0] else 'Unknown';hand['source']='native_bpu';hand['confidence']=None
   result=native.get(hand['hand_id'])
   if result and result['value']==value:hand['confidence']=result['confidence'];hand['confidence_source']='native_log_near_time';hand['exact_frame_match']=False;hand['raw_group']=result['raw_group'];hand['threshold']=result['threshold']
  drawn=render(im,raw,people,hands);detections=[]
  for t in raw:
   for roi in t['rois']:
    hand=next((h for h in hands if roi['type']=='hand' and h['hand_id']==t['track_id']),None)
    detections.append({'name':roi['type'],'bbox':roi['bbox'],'track_id':t['track_id'],'score':roi['score'],'score_valid':False,'gesture':hand['label'] if hand else None})
  perfs={}
  for perf in msg.perfs:
   ss,ee=perf.stamp_start,perf.stamp_end
   if ss.sec and ee.sec:
    elapsed=(ee.sec-ss.sec)*1000+(ee.nanosec-ss.nanosec)/1e6
    if 0<=elapsed<10000:perfs[perf.type]=elapsed
  infer=sum(v for k,v in perfs.items() if k.endswith('_predict_infer') or k.endswith('_predict'))
  fps=count/max(.001,time.monotonic()-first);lat=(time.monotonic()-starts[key])*1000
  cv2.rectangle(drawn,(0,0),(drawn.shape[1],28),(20,25,30),-1);cv2.putText(drawn,f'TROS {fps:.1f} FPS | BPU {infer:.1f} ms | people {len(people)}',(8,20),0,.52,(255,255,255),1)
  data={'result_source':result_source,'mode':'tros','detections':detections,'persons':people,'hands':hands,'perfs':perfs,'inference_ms':infer,'fps':fps,'pipeline_ms':lat,'frame_count':count,'source_frame':key,'source_revision':ordering.revision,'source_stamp':msg.header.stamp.sec+msg.header.stamp.nanosec/1e9,'updated_at':time.time(),'published_monotonic':time.monotonic(),'source_age_ms':lat,'width':im.shape[1],'height':im.shape[0],'gesture_diagnostics':{'input_transform':tr,'filtered_hand_rois_total':filtered_count,'hand_keypoint_counts':[len(h['keypoints']) for h in hands],'raw_body_rois':sum(r['type']=='body' for t in raw for r in t['rois']),'accepted_persons':len(people),'native_ros_confidence_missing':True,'log_confidence_exact_frame_match':False,'scale':a.gesture_scale}}
  cv2.imwrite(str(out/'latest.tmp.jpg'),drawn);os.replace(out/'latest.tmp.jpg',out/'latest.jpg');(out/'latest.tmp.json').write_text(json.dumps(data));os.replace(out/'latest.tmp.json',out/'latest.json')
 def flush_body_fallback():
  # Some downstream nodes suppress empty-hand messages. Body output still proves
  # detector execution and is needed for an empty scene to expire person sessions.
  for key,(message,received) in list(pending_bodies.items()):
   if time.monotonic()-received>.25:cb(message,'body_fallback')
 sub=node.create_subscription(PerceptionTargets,'/audit/gesture',cb,4)
 commands=[('body','mono2d_body_detection',['-p','is_shared_mem_sub:=0','-p','ros_img_topic_name:=/audit/image','-p','ai_msg_pub_topic_name:=/audit/body_native']),('hand','hand_lmk_detection',['-p','is_shared_mem_sub:=0','-p','feed_type:=0','-p','ai_msg_sub_topic_name:=/audit/body','-p','ai_msg_pub_topic_name:=/audit/hand','-r','/image_raw:=/audit/image']),('gesture','hand_gesture_detection',['-p','ai_msg_sub_topic_name:=/audit/hand','-p','ai_msg_pub_topic_name:=/audit/gesture'])]
 def read_native(pipe):
  for line in iter(pipe.readline,''):logger.info(line.rstrip())
  pipe.close()
 try:
  for name,pkg,args in commands:
   d='/opt/tros/humble/lib/'+pkg
   if name=='gesture':
    proc=subprocess.Popen([d+'/'+pkg,'--ros-args','--log-level','info']+args,cwd=d,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1);procs.append(proc)
    t=threading.Thread(target=read_native,args=(proc.stdout,),daemon=True);readers.append(t);t.start()
   else:
    h=open(out/(name+'.log'),'w');handles.append(h);procs.append(subprocess.Popen([d+'/'+pkg,'--ros-args','--log-level','warn']+args,cwd=d,stdout=h,stderr=subprocess.STDOUT))
  for _ in range(30):rclpy.spin_once(node,timeout_sec=.1)
  i=0;first=time.monotonic()
  while running:
   if any(proc.poll() is not None for proc in procs):raise RuntimeError('native perception node exited')
   cycle=time.monotonic()
   if not inflight.room(cycle):
    spin_cycle(lambda timeout:rclpy.spin_once(node,timeout_sec=timeout),flush_body_fallback,cycle+.02,lambda:running)
    continue
   try:
    with urllib.request.urlopen(a.url,timeout=3) as r:im=cv2.imdecode(np.frombuffer(r.read(),np.uint8),1)
    if im is None:raise ValueError('bad camera frame')
   except Exception as exc:print(type(exc).__name__,flush=True);spin_cycle(lambda timeout:rclpy.spin_once(node,timeout_sec=timeout),flush_body_fallback,time.monotonic()+.1,lambda:running);continue
   pull_ms=(time.monotonic()-cycle)*1000
   canvas,tr=prepare_gesture_frame(im,a.gesture_scale);key=str(i);i+=1;images[key]=im;transforms[key]=tr
   if len(images)>40:
    old=next(iter(images));images.pop(old);starts.pop(old,None);transforms.pop(old,None);emitted.discard(old);pending_bodies.pop(old,None)
   yuv=cv2.cvtColor(canvas,cv2.COLOR_BGR2YUV_I420).reshape(-1);n=960*544;uv=np.empty(n//2,np.uint8);uv[0::2]=yuv[n:n+n//4];uv[1::2]=yuv[n+n//4:];nv12=np.concatenate((yuv[:n],uv))
   msg=Image();msg.height=544;msg.width=960;msg.encoding='nv12';msg.step=960;msg.data=array.array('B',nv12.tobytes());msg.header.stamp=node.get_clock().now().to_msg();msg.header.frame_id=key;starts[key]=time.monotonic();inflight.publish(key,time.monotonic());pub.publish(msg)
   late=time.monotonic()>=cycle+1/a.fps
   overruns+=int(late)
   spins=spin_cycle(lambda timeout:rclpy.spin_once(node,timeout_sec=timeout),flush_body_fallback,cycle+1/a.fps,lambda:running)
   if time.monotonic()-health_last>=1:
    health_last=time.monotonic();health={'updated_at':time.time(),'input_frames':i,'output_frames':count,'http_pull_ms':pull_ms,'cycle_ms':(time.monotonic()-cycle)*1000,'input_overruns':overruns,'ros_spins_last_cycle':spins,'pending_bodies':len(pending_bodies),'images':len(images),'inflight':len(inflight.pending),'expired_inputs':inflight.expired,'late_results_dropped':ordering.late_drops,'nodes_alive':[proc.poll() is None for proc in procs]}
    (out/'health.tmp.json').write_text(json.dumps(health));os.replace(out/'health.tmp.json',out/'health.json')
 finally:
  for proc in procs:
   if proc.poll() is None:proc.send_signal(signal.SIGINT)
  for proc in procs:
   try:proc.wait(timeout=4)
   except subprocess.TimeoutExpired:proc.kill();proc.wait()
  for h in handles:h.close()
  for t in readers:t.join(timeout=2)
  rotating.close();logger.removeHandler(rotating);node.destroy_node();rclpy.shutdown()
if __name__=='__main__':main()
