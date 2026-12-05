#!/usr/bin/env python3
"""Isolated BPU two-instance composite replay, disappear and return validation."""
import array,json,os,signal,subprocess,time
from pathlib import Path
os.environ['ROS_DOMAIN_ID']='88';os.environ['ROS_LOCALHOST_ONLY']='1'
import cv2,numpy as np,rclpy
from sensor_msgs.msg import Image
from ai_msgs.msg import PerceptionTargets
from rclpy.node import Node
from person_interaction import PersonInteraction
ROOT=Path.home()/'digua-yolo';OUT=ROOT/'results/interaction/multi-person';OUT.mkdir(parents=True,exist_ok=True)
def main():
 source=cv2.imread(str(ROOT/'results/interaction/person-source.jpg'))
 if source is None:raise RuntimeError('missing recorded source')
 tile=cv2.resize(source,(480,272));canvas=np.zeros((544,960,3),np.uint8);canvas[136:408,:480]=tile;canvas[136:408,480:]=tile;cv2.imwrite(str(OUT/'composite-input.jpg'),canvas)
 rclpy.init();node=Node('multi_person_validation');pub=node.create_publisher(Image,'/interaction_test/image',3);tracker=PersonInteraction();rows=[];images={}
 def cb(msg):
  ds=[]
  for t in msg.targets:
   for roi in t.rois:
    if roi.type=='body':
     b=roi.rect;ds.append({'track_id':int(t.track_id),'bbox':[b.x_offset,b.y_offset,b.x_offset+b.width,b.y_offset+b.height],'score':float(roi.confidence)})
  state=tracker.update(ds);rows.append({'frame':msg.header.frame_id,'detections':ds,'state':state})
  if len(ds)>=2:
   im=images[msg.header.frame_id].copy()
   for d in ds:
    x,y,x2,y2=d['bbox'];cv2.rectangle(im,(x,y),(x2,y2),(0,255,0),2);cv2.putText(im,'ID '+str(d['track_id']),(x,max(20,y-4)),0,.6,(0,255,0),1)
   cv2.imwrite(str(OUT/'detected.jpg'),im)
 sub=node.create_subscription(PerceptionTargets,'/interaction_test/body',cb,4)
 pkg='/opt/tros/humble/lib/mono2d_body_detection';log=(OUT/'native.log').open('w')
 proc=subprocess.Popen([pkg+'/mono2d_body_detection','--ros-args','--log-level','warn','-p','is_shared_mem_sub:=0','-p','ros_img_topic_name:=/interaction_test/image','-p','ai_msg_pub_topic_name:=/interaction_test/body'],cwd=pkg,stdout=log,stderr=subprocess.STDOUT)
 try:
  for _ in range(30):rclpy.spin_once(node,timeout_sec=.1)
  for i in range(55):
   im=np.zeros_like(canvas) if 20<=i<35 else canvas;key=str(i);images[key]=im
   yuv=cv2.cvtColor(im,cv2.COLOR_BGR2YUV_I420).reshape(-1);n=960*544;uv=np.empty(n//2,np.uint8);uv[0::2]=yuv[n:n+n//4];uv[1::2]=yuv[n+n//4:]
   msg=Image();msg.header.frame_id=key;msg.header.stamp=node.get_clock().now().to_msg();msg.height=544;msg.width=960;msg.step=960;msg.encoding='nv12';msg.data=array.array('B',np.concatenate((yuv[:n],uv)).tobytes());pub.publish(msg)
   deadline=time.monotonic()+.2
   while time.monotonic()<deadline:rclpy.spin_once(node,timeout_sec=.01)
  for _ in range(10):rclpy.spin_once(node,timeout_sec=.1)
 finally:
  proc.send_signal(signal.SIGINT)
  try:proc.wait(timeout=5)
  except subprocess.TimeoutExpired:proc.kill();proc.wait()
  log.close();node.destroy_node();rclpy.shutdown()
 summary={'input':'recorded single person duplicated into two image instances; NOT two live people','frames_received':len(rows),'max_body_detections':max((len(r['detections']) for r in rows),default=0),'events':tracker.events_after()['events'],'first_visible_ids':sorted({d['track_id'] for r in rows if int(r['frame'])<20 for d in r['detections']}),'return_ids':sorted({d['track_id'] for r in rows if int(r['frame'])>=35 for d in r['detections']})}
 (OUT/'results.json').write_text(json.dumps({'summary':summary,'frames':rows},indent=2));print(json.dumps(summary,indent=2))
if __name__=='__main__':main()
