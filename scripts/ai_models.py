#!/usr/bin/env python3
"""Adapters for installed X5 binaries; no torch, downloads or new runtimes.
DFL/NMS/mask reconstruction follows the official D-Robotics Model Zoo protocol.
Local hrt_model_exec output, not filename or current web examples, defines shapes.
"""
import time
import json,os,subprocess,shlex
from pathlib import Path
import cv2
import numpy as np
from camera_yolov5 import s, infer as infer_v5, draw

ROOT='/opt/hobot/model/x5/basic/'
MODEL_OPTIONS={
 'yolov5':{'label':'YOLOv5s 检测','file':'yolov5s_672x672_nv12.bin','task':'detection'},
 'yolov8':{'label':'YOLOv8n 检测','file':'yolov8_640x640_nv12.bin','task':'detection'},
 'yolov10':{'label':'YOLOv10n 检测','file':'yolov10_640x640_nv12.bin','task':'detection'},
 'yolov8-seg':{'label':'YOLOv8n 实例分割','file':'yolov8_seg_640x640_nv12.bin','task':'instance-segmentation'},
}
MODEL_OPTIONS['tros-body']={'label':'人体 / 跟踪 / 手势（TROS）','task':'body-tracking-gesture'}
NAMES=open('/app/pydev_demo/07_yolov5_sample/coco_classes.names').read().splitlines()

def float_tensor(output):
    a=output.buffer
    scale=output.properties.scale_data
    if np.issubdtype(a.dtype,np.integer):
        if not len(scale): raise ValueError('integer tensor missing quantization scale')
        a=a.astype(np.float32)*np.asarray(scale,dtype=np.float32).reshape((1,)*(a.ndim-1)+(-1,))
    return a

class ModelSession:
    def __init__(self,name='yolov5'):
        self.name=name;self.config=MODEL_OPTIONS[name]
        self.worker=None;self.worker_log=None;self.last_worker_frame=-1;self.worker_started=time.time();self.worker_started_monotonic=time.monotonic()
        self.last_meta=None
        if name=='tros-body':
            root=Path(__file__).resolve().parent
            self.worker_out=Path(os.environ.get('DIGUA_RUNTIME_DIR',str(root/'results')))/'tros-live';self.worker_out.mkdir(parents=True,exist_ok=True)
            self.worker_log=(self.worker_out/'worker.log').open('ab')
            worker=root/'tros_live_worker.py'
            if not worker.exists():worker=root/'scripts/tros_live_worker.py'
            self.worker=subprocess.Popen(['/bin/bash','-c','source /opt/tros/humble/setup.bash; exec /usr/bin/python3 '+shlex.quote(str(worker))+' --output '+shlex.quote(str(self.worker_out))],cwd=root,stdin=subprocess.DEVNULL,stdout=self.worker_log,stderr=subprocess.STDOUT,start_new_session=True)
            self.shape_info=[];return
        self.model=s.dnn.load(ROOT+self.config['file'])[0]
        self.h,self.w=s.get_hw(self.model.inputs[0].properties)
        self.segment=name=='yolov8-seg'
        if name!='yolov5':
            expected=10 if self.segment else 6
            if len(self.model.outputs)!=expected:raise ValueError(f'unsupported outputs: {len(self.model.outputs)}, expected {expected}')
        self.shape_info=[{'shape':list(o.properties.shape),'dtype':str(o.properties.dtype),'layout':o.properties.layout,'scale_count':len(o.properties.scale_data)} for o in self.model.outputs]
    def close(self):
        if self.worker is not None:
            if self.worker.poll() is None:
                self.worker.terminate()
                try:self.worker.wait(timeout=18)
                except subprocess.TimeoutExpired:
                    # Only this worker's explicitly created process group is ours.
                    import signal
                    os.killpg(self.worker.pid,signal.SIGKILL);self.worker.wait()
            self.worker_log.close();self.worker=None
    def predict(self,img):
        if self.name=='tros-body':
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                if self.worker.poll() is not None:raise RuntimeError('TROS bridge exited; see results/tros-live/worker.log')
                try:
                    data=json.loads((self.worker_out/'latest.json').read_text())
                    stamp=data.get('published_monotonic')
                    fresh=(isinstance(stamp,(int,float)) and stamp>=self.worker_started_monotonic and 0<=time.monotonic()-stamp<=2) if stamp is not None else data['updated_at']>=self.worker_started and 0<=time.time()-data['updated_at']<=2
                    if not fresh or (data['frame_count'],data.get('source_revision',0))==self.last_worker_frame:
                        time.sleep(.01);continue
                    rendered=cv2.imread(str(self.worker_out/'latest.jpg'))
                    if rendered is None:time.sleep(.01);continue
                    self.last_worker_frame=(data['frame_count'],data.get('source_revision',0));self.last_meta=data
                    return data['detections'],data['inference_ms'],data['pipeline_ms'],rendered
                except (OSError,ValueError,KeyError):time.sleep(.02)
            raise RuntimeError('TROS bridge did not produce fresh results within 20 seconds')
        if self.name=='yolov5':
            begin=time.perf_counter(); ds,bpu,_=infer_v5(self.model,img); rendered=draw(img,ds)
            return ds,bpu,(time.perf_counter()-begin)*1000,rendered
        begin=time.perf_counter()
        resized=cv2.resize(img,(self.w,self.h),interpolation=cv2.INTER_AREA)
        nv=s.bgr2nv12_opencv(resized);t=time.perf_counter();outputs=self.model.forward(nv);bpu=(time.perf_counter()-t)*1000
        boxes=[];scores=[];classes=[];coeffs=[]
        step=3 if self.segment else 2
        for head,stride in enumerate([8,16,32]):
            j=head*step
            logits=float_tensor(outputs[j]).reshape(-1,80)
            ids=logits.argmax(axis=1); max_logits=logits[np.arange(len(ids)),ids]
            valid=np.flatnonzero(max_logits>np.log(.4/.6))
            if not len(valid):continue
            reg=float_tensor(outputs[j+1]).reshape(-1,4,16)[valid]
            reg-=reg.max(axis=2,keepdims=True);prob=np.exp(reg);prob/=prob.sum(axis=2,keepdims=True)
            distance=(prob*np.arange(16,dtype=np.float32)).sum(axis=2)*stride
            centers=np.column_stack(((valid%(self.w//stride)+.5)*stride,(valid//(self.w//stride)+.5)*stride))
            bb=np.column_stack((centers-distance[:,:2],centers+distance[:,2:]))
            boxes.append(bb);scores.append(1/(1+np.exp(-np.clip(max_logits[valid],-80,80))));classes.append(ids[valid])
            if self.segment:coeffs.append(float_tensor(outputs[j+2]).reshape(-1,32)[valid])
        if not boxes:return [],bpu,(time.perf_counter()-begin)*1000,img.copy()
        boxes=np.concatenate(boxes);scores=np.concatenate(scores);classes=np.concatenate(classes)
        coeffs=np.concatenate(coeffs) if self.segment else None
        keep=[]
        for cid in np.unique(classes):
            indices=np.flatnonzero(classes==cid)
            xywh=boxes[indices].copy();xywh[:,2:]-=xywh[:,:2]
            selected=np.asarray(cv2.dnn.NMSBoxes(xywh.tolist(),scores[indices].tolist(),.4,.45)).reshape(-1)
            keep.extend(indices[selected].tolist())
        keep=sorted(keep,key=lambda i:float(scores[i]),reverse=True)[:20]
        ih,iw=img.shape[:2]; ds=[];rendered=img.copy()
        if self.segment and keep:
            # The installed prototype has shape [1,160,160,32] despite NCHW metadata.
            proto=float_tensor(outputs[9])
            if proto.shape[-1]!=32:raise ValueError(f'unsupported prototype shape {proto.shape}')
            proto=proto.reshape(160,160,32)
        for i in keep:
            b=boxes[i].copy(); b[[0,2]]*=iw/self.w;b[[1,3]]*=ih/self.h
            b[[0,2]]=np.clip(b[[0,2]],0,iw-1);b[[1,3]]=np.clip(b[[1,3]],0,ih-1)
            d={'bbox':b.tolist(),'score':float(scores[i]),'id':int(classes[i]),'name':NAMES[int(classes[i])]}
            if self.segment:
                mask_logits=np.einsum('hwc,c->hw',proto,coeffs[i],optimize=False)
                grid=boxes[i]*.25;x1,y1,x2,y2=np.clip(grid.astype(int),0,160)
                mask=np.zeros((160,160),dtype=np.uint8)
                if x2>x1 and y2>y1:mask[y1:y2,x1:x2]=(mask_logits[y1:y2,x1:x2]>0).astype(np.uint8)
                mask=cv2.resize(mask,(iw,ih),interpolation=cv2.INTER_NEAREST).astype(bool)
                color=np.array([70,190,65],dtype=np.float32)
                rendered[mask]=(rendered[mask]*.55+color*.45).astype(np.uint8)
                d['mask_pixels']=int(mask.sum());d['mask_fraction']=float(mask.mean())
            ds.append(d)
        rendered=draw(rendered,ds)
        return ds,bpu,(time.perf_counter()-begin)*1000,rendered
