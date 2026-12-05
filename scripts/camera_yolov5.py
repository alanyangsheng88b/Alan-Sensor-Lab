#!/usr/bin/env python3
"""RDK X5: reuse installed YOLOv5 model and official ctypes postprocessor."""
import argparse, ctypes, importlib.util, json, time
from pathlib import Path
import cv2
import numpy as np
spec=importlib.util.spec_from_file_location('official','/app/pydev_demo/07_yolov5_sample/test_yolov5.py')
s=importlib.util.module_from_spec(spec); spec.loader.exec_module(s)

def infer(model,img):
    start=time.perf_counter(); h,w=s.get_hw(model.inputs[0].properties)
    nv=s.bgr2nv12_opencv(cv2.resize(img,(w,h),interpolation=cv2.INTER_AREA))
    t=time.perf_counter(); outputs=model.forward(nv); forward=time.perf_counter()-t
    info=s.Yolov5PostProcessInfo_t(h,w,img.shape[0],img.shape[1],.4,.45,20,0)
    tensors=(s.hbDNNTensor_t*len(outputs))()
    # Keep buffers and scales alive until the native postprocessor completes.
    buffers=[o.buffer for o in outputs]; scales=[o.properties.scale_data for o in outputs]
    for i,o in enumerate(outputs):
        tensors[i].properties.tensorLayout=s.get_TensorLayout(o.properties.layout)
        tensors[i].properties.quantiType=2 if len(scales[i]) else 0
        if len(scales[i]): tensors[i].properties.scale.scaleData=scales[i].ctypes.data_as(ctypes.POINTER(ctypes.c_float))
        tensors[i].sysMem[0].virAddr=buffers[i].ctypes.data
        for j,n in enumerate(o.properties.shape): tensors[i].properties.validShape.dimensionSize[j]=n
        s.libpostprocess.Yolov5doProcess(tensors[i],ctypes.pointer(info),i)
    detections=json.loads(s.get_Postprocess_result(ctypes.pointer(info)).decode()[16:])
    return detections,forward*1000,(time.perf_counter()-start)*1000

def draw(img,ds):
    out=img.copy()
    for d in ds:
        x1,y1,x2,y2=map(int,d['bbox']); cv2.rectangle(out,(x1,y1),(x2,y2),(0,255,0),2)
        cv2.putText(out,f"{d['name']} {d['score']:.2f}",(x1,max(15,y1-5)),cv2.FONT_HERSHEY_SIMPLEX,.5,(0,255,0),1)
    return out

def main():
    p=argparse.ArgumentParser(); p.add_argument('--rotate',type=int,choices=[0,180],default=0); p.add_argument('--frames',type=int,default=120); p.add_argument('--output',default='camera-results'); a=p.parse_args()
    dest=Path(a.output); dest.mkdir(parents=True,exist_ok=True)
    model=s.dnn.load('/app/pydev_demo/models/yolov5s_672x672_nv12.bin')[0]
    cap=cv2.VideoCapture('/dev/video0',cv2.CAP_V4L2)
    try:
        if not cap.isOpened(): raise RuntimeError('camera open failed')
        cap.set(cv2.CAP_PROP_FOURCC,cv2.VideoWriter_fourcc(*'MJPG')); cap.set(cv2.CAP_PROP_FRAME_WIDTH,640); cap.set(cv2.CAP_PROP_FRAME_HEIGHT,480); cap.set(cv2.CAP_PROP_FPS,30)
        print('CAPTURE',json.dumps({'width':cap.get(3),'height':cap.get(4),'fps_requested_driver':cap.get(5),'fourcc':int(cap.get(6))}),flush=True)
        for _ in range(10):
            ok,img=cap.read()
            if not ok: raise RuntimeError('warmup capture failed')
        if a.rotate==180: img=cv2.rotate(img,cv2.ROTATE_180)
        if not cv2.imwrite(str(dest/'capture.jpg'),img): raise RuntimeError('save capture failed')
        for _ in range(3): infer(model,img)
        rows=[]; best=(-1,None,None); start=time.perf_counter()
        for n in range(a.frames):
            frame_start=time.perf_counter(); ok,img=cap.read()
            if not ok: raise RuntimeError(f'capture failed frame {n}')
            if a.rotate==180: img=cv2.rotate(img,cv2.ROTATE_180)
            ds,forward,total=infer(model,img)
            row={'frame':n,'bpu_forward_ms':forward,'pre_infer_post_ms':total,'capture_pre_infer_post_ms':(time.perf_counter()-frame_start)*1000,'detections':ds}; rows.append(row)
            if len(ds)>best[0]: best=(len(ds),img.copy(),ds)
        elapsed=time.perf_counter()-start
        summary={'frames':len(rows),'elapsed_s':elapsed,'pipeline_fps':len(rows)/elapsed,'bpu_forward_ms_mean':float(np.mean([r['bpu_forward_ms'] for r in rows])),'bpu_forward_ms_p95':float(np.percentile([r['bpu_forward_ms'] for r in rows],95)),'pre_infer_post_ms_mean':float(np.mean([r['pre_infer_post_ms'] for r in rows])),'frames_with_detections':sum(bool(r['detections']) for r in rows),'best_detections':best[2]}
        (dest/'detections.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)); (dest/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
        if not cv2.imwrite(str(dest/'detected.jpg'),draw(best[1],best[2])): raise RuntimeError('save detection failed')
        print('SUMMARY',json.dumps(summary),flush=True)
    finally: cap.release()
if __name__=='__main__': main()
