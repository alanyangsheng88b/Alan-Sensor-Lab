#!/usr/bin/env python3
"""Local-only MJPEG server. Latest-frame capture avoids a growing video queue."""
import argparse
from collections import deque
from tros_health import Recovery
from health_monitor import HealthMonitor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import signal
import threading
import uuid
from person_interaction import PersonInteraction
import time
import cv2
import numpy as np
from ai_models import ModelSession, MODEL_OPTIONS

PAGE='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>地瓜 YOLO 实时检测</title><style>body{margin:24px;background:#101820;color:#edf6f9;font:16px system-ui}main{max-width:1000px;margin:auto}img{width:100%;height:auto;background:#000;border-radius:12px}select{padding:8px;margin:10px}a{color:#99d9df}button{padding:8px 14px;margin:10px 8px 10px 0}#status{white-space:pre-wrap;line-height:1.7}small{color:#a9bbc7}</style><main><h1>地瓜 YOLO 实时检测</h1><a href="/health">系统健康与故障历史</a><img id="video" src="/stream.mjpg" alt="等待摄像头画面"><div><label>AI 模型 <select id="model" onchange="chooseModel(this.value)"><option value="yolov5">YOLOv5s 检测</option><option value="yolov8">YOLOv8n 检测</option><option value="yolov10">YOLOv10n 检测</option><option value="yolov8-seg">YOLOv8n 实例分割</option><option value="tros-body">人体 / 跟踪 / 手势（TROS）</option></select></label><button onclick="rotate()">旋转 180°</button><button onclick="document.getElementById('video').src='/stream.mjpg?t='+Date.now()">重新连接</button></div><div id="status">正在连接…</div><p id="wireless">无线联动状态等待中…</p><section id="interactionPanel" style="display:none"><h2>人体交互</h2><p><a href="/interaction-report" target="_blank">本次交互 Demo 验收与操作说明</a></p><p id="personCount"></p><div id="people"></div><p id="handInfo"></p><h3>最近事件</h3><pre id="events" style="white-space:pre-wrap"></pre><a href="/events" target="_blank">事件 JSON 接口</a> · <a href="/interaction" target="_blank">人物与关键点接口</a><p><small>进入/离开按人体 ID 会话统计；短暂漏检容忍 1.5 秒，切换模式会结束当前会话。手势分数至少0.90、连续3帧确认后才产生事件，冷却2秒。接口仅提供数据，尚未连接灯光或电机。</small></p></section><p><a href="/comparison" target="_blank">模型测试对比与完整资源盘点</a></p><small>绿色框：类别和置信度。FPS 是检测处理速度；处理耗时不含摄像头曝光和浏览器显示。旋转按钮可适配摄像头安装方向。</small></main><script>let eventCursor=0,eventInstance=null,eventRows=[],interactionBusy=false,statusBusy=false;async function getJSON(path){let controller=new AbortController(),timer=setTimeout(()=>controller.abort(),4000);try{let r=await fetch(path,{cache:'no-store',signal:controller.signal});if(!r.ok)throw new Error(r.status);return await r.json();}finally{clearTimeout(timer);}}async function updateInteraction(model){let panel=document.getElementById('interactionPanel');panel.style.display=model==='tros-body'?'block':'none';if(model!=='tros-body'||interactionBusy)return;interactionBusy=true;try{let i=await getJSON('/interaction'),e=await getJSON('/events?after='+eventCursor);if(eventInstance!==e.server_instance){eventCursor=0;eventRows=[];eventInstance=e.server_instance;e=await getJSON('/events?after=0');}eventCursor=e.latest_event_id;eventRows=Array.from(new Map(eventRows.concat(e.events).map(e=>[e.id,e])).values()).slice(-8);document.getElementById('personCount').textContent=(i.stale?'数据暂未更新 | ':'')+'当前会话 '+i.count+' 人';let people=document.getElementById('people');people.replaceChildren();for(let p of i.people){let d=document.createElement('p');d.textContent='人物 #'+p.session_id+'（跟踪 ID '+p.track_id+'） | 停留 '+p.dwell_seconds.toFixed(1)+' 秒'+(p.missing_seconds>.2?' | 暂时未见':'');people.appendChild(d);}document.getElementById('handInfo').textContent=(i.hands||[]).map(h=>'手 #'+h.hand_id+' → '+(h.person_id===null?'未关联人物':'人物跟踪ID '+h.person_id)+' | '+(h.label==='Unknown'?'未识别有效手势':h.label)+(h.confidence===null||h.label==='Unknown'?'':' '+h.confidence.toFixed(3))).join('；')||'暂未检测到有效手部';document.getElementById('events').textContent=eventRows.map(e=>'#'+e.id+' '+e.type+' | 人物会话 '+e.session_id+(e.label?' | '+e.label:'')+(e.dwell_seconds===undefined?'':' | 停留 '+e.dwell_seconds.toFixed(1)+' 秒')).join('\\n')||'等待进入、离开或有效手势事件';}catch(e){document.getElementById('personCount').textContent='交互数据连接中断';}finally{interactionBusy=false;}}async function chooseModel(name){document.getElementById("status").textContent="切换模型中…";await fetch("/model?name="+encodeURIComponent(name),{method:"POST"});}async function rotate(){await fetch('/rotate',{method:'POST'});}setInterval(async()=>{if(statusBusy)return;statusBusy=true;try{let t=performance.now(),s=await getJSON('/status');updateInteraction(s.model);let w=s.wireless||{};document.getElementById('wireless').textContent='RDK 在线 · ESP32 '+(w.esp_online?'在线':'未连接')+' · '+(w.transport||'无线未启用')+' · ACK '+(w.last_ack_seq||'—')+' · ESP已应用人数 '+(w.esp_online?w.people:'—')+(w.error?' · '+w.error:'');if(s.requested_model===s.model)document.getElementById('model').value=s.model;document.getElementById('status').textContent=s.error?'异常：'+s.error:`${s.model} · ${s.detection_scope||''}${s.model_error?'（切换失败：'+s.model_error+'）':''} | ${s.fps.toFixed(1)} FPS | BPU ${s.bpu_ms.toFixed(1)} ms | 处理 ${s.processing_ms.toFixed(1)} ms | HTTP 往返 ${(performance.now()-t).toFixed(0)} ms\n帧号 ${s.frames} | 连续运行 ${s.uptime_s.toFixed(0)} 秒 | 旋转 ${s.rotation}° | ${s.detections.map(d=>d.name+(d.score_valid===false?'':' '+d.score.toFixed(2))).join('、')||'暂无目标'}`;}catch(e){document.getElementById('status').textContent='连接中断，请检查 SSH 隧道';document.getElementById('wireless').textContent='RDK连接中断 · ESP32状态未知（不使用旧ACK判定在线）';}finally{statusBusy=false;}},1000);</script></html>'''

class Pipeline:
    def __init__(self,args):
        self.args=args; self.cv=threading.Condition(); self.stop=threading.Event()
        self.frame=None; self.capture_time=0; self.capture_id=0; self.jpeg=None
        self.interaction=PersonInteraction();self.instance_id=uuid.uuid4().hex;self.interaction_meta={}
        self.model_name='yolov5'; self.requested_model='yolov5'; self.model_error=None
        self.health_directory=Path(os.environ.get('DIGUA_HEALTH_DIR',str(Path.home()/'.local/state/digua-yolo/health')));self.health_directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.recovery_events=deque(maxlen=100);self.recovery_started={}
        self.recovery_logger=logging.getLogger('recovery');self.recovery_logger.setLevel(logging.INFO)
        self.recovery_handler=RotatingFileHandler(self.health_directory/'recovery.jsonl',maxBytes=262144,backupCount=2);self.recovery_logger.addHandler(self.recovery_handler)
        self.model_request_generation=0
        self.frames=0; self.rotation=args.rotate; self.error=None; self.started=time.monotonic()
        self.stats={'fps':0.,'bpu_ms':0.,'processing_ms':0.,'frames':0,'detections':[]}
        self.samples=deque(maxlen=1800); self.clients=0
    def recovery_event(self,module,action,result):
        now=time.monotonic();duration=None
        if result in ('failed','attempt'):self.recovery_started.setdefault(module,now)
        elif result=='success':
            start=self.recovery_started.pop(module,None)
            if start is not None:duration=now-start
        row={'time':time.time(),'module':module,'action':action,'result':result,'duration_s':duration}
        with self.cv:self.recovery_events.append(row)
        self.recovery_logger.info(json.dumps(row))
    def capture(self):
        from camera_capture import capture_frames
        def open_camera():
            cap=cv2.VideoCapture('/dev/video0',cv2.CAP_V4L2)
            cap.set(cv2.CAP_PROP_FOURCC,cv2.VideoWriter_fourcc(*'MJPG'))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH,640);cap.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
            cap.set(cv2.CAP_PROP_FPS,30);cap.set(cv2.CAP_PROP_BUFFERSIZE,1)
            return cap
        try:
            for frame,captured in capture_frames(open_camera,self.stop,lambda reason:self.recovery_event('camera',reason,'attempt' if reason=='camera_reopening' else 'failed')):
                with self.cv:
                    self.frame=frame;self.capture_time=captured;self.capture_id+=1;self.cv.notify_all()
                if 'camera' in self.recovery_started:self.recovery_event('camera','camera_recovered','success')
        except Exception as e:self.fail(e)
    def fail(self,e):
        with self.cv:
            self.error=str(e); self.stop.set(); self.cv.notify_all()
        print('ERROR',self.error,flush=True)
    def process(self):
        try:
            session=ModelSession('yolov5')
            last=-1; times=deque(maxlen=60); recovery=Recovery(); retry_at=0.; desired_tros=False;request_generation=-1
            log=Path(self.args.output)/'frames.jsonl'
            logger=logging.getLogger('frames'); logger.setLevel(logging.INFO)
            handler=RotatingFileHandler(log,maxBytes=5_000_000,backupCount=2); logger.addHandler(handler)
            try:
                while not self.stop.is_set():
                    with self.cv:
                        if not self.cv.wait_for(lambda:self.stop.is_set() or self.capture_id!=last and self.frame is not None,timeout=5): raise RuntimeError('no camera frame for 5 seconds')
                        if self.stop.is_set(): break
                        img=self.frame.copy(); captured=self.capture_time; last=self.capture_id; rotation=self.rotation; requested=self.requested_model;generation=self.model_request_generation
                    if rotation==180: img=cv2.rotate(img,cv2.ROTATE_180)
                    if generation!=request_generation:
                        request_generation=generation;desired_tros=requested=='tros-body';retry_at=0.;recovery=Recovery()
                    if requested=='tros-body':desired_tros=True
                    elif self.model_error is None:desired_tros=False
                    if desired_tros and session.name=='yolov5' and time.monotonic()>=retry_at and recovery.restarts<3:
                        requested='tros-body'
                    if requested!=session.name and time.monotonic()>=retry_at:
                        try:
                            if requested=='tros-body':self.recovery_event('tros','tros_local_retry','attempt')
                            candidate=ModelSession(requested); candidate.predict(img)
                            with self.cv:superseded=generation!=self.model_request_generation
                            if superseded:
                                candidate.close();continue
                            previous=session;session=candidate;previous.close(); times.clear();recovery.healthy()
                            if previous.name=='tros-body':
                                with self.cv:self.interaction.reset('mode_changed');self.interaction_meta={}
                            with self.cv:
                                self.model_name=requested; self.requested_model=requested; self.model_error=None; self.samples.clear()
                            if requested=='tros-body':self.recovery_event('tros','tros_recovered','success')
                        except Exception as e:
                            if requested=='tros-body':
                                recovery.retry(time.monotonic());retry_at=recovery.next_retry
                            if 'candidate' in locals() and candidate is not session:candidate.close()
                            with self.cv:
                                self.model_error=str(e); self.requested_model=session.name
                            print('SWITCH_FAILED',str(e),flush=True)
                    try:
                        ds,bpu_ms,_,rendered=session.predict(img)
                        recovery.healthy()
                        if session.name=='tros-body':
                            with self.cv:self.model_error=None
                            if 'tros' in self.recovery_started:self.recovery_event('tros','tros_recovered','success')
                    except Exception as e:
                        if session.name=='yolov5':raise
                        with self.cv:self.model_error=str(e)
                        self.recovery_event('tros','tros_source_failure','failed')
                        if not recovery.failed(e,time.monotonic()):continue
                        session.close();session=ModelSession('yolov5');times.clear()
                        with self.cv:
                            self.model_name=self.requested_model='yolov5';self.model_error=str(e);self.samples.clear()
                            desired_tros=True;recovery.retry(time.monotonic());retry_at=recovery.next_retry;self.interaction.reset('backend_failed');self.interaction_meta={}
                        self.recovery_event('tros','yolov5_fallback','failed')
                        ds,bpu_ms,_,rendered=session.predict(img)
                    now=time.monotonic()
                    if session.name=='tros-body':
                        meta=session.last_meta;captured=now-max(0,time.time()-meta['source_stamp'])
                        gestures=[{'person_id':h['person_id'],'label':h['label'],'confidence':h['confidence'],'source':'native_bpu_log_near_time','hand_id':h['hand_id'],'confidence_exact_frame_match':False} for h in meta.get('hands',[]) if h.get('person_id') is not None and h.get('label') not in [None,'Unknown','Background'] and h.get('confidence') is not None and h['confidence']>=.5]
                        with self.cv:
                            interaction=self.interaction.update(meta.get('persons',[]),gestures,now)
                            self.interaction_meta={'hands':meta.get('hands',[]),'persons':meta.get('persons',[]),'gesture_diagnostics':meta.get('gesture_diagnostics',{}),'source_frame':meta.get('source_frame'),'source_revision':meta.get('source_revision',0),'updated_at':meta.get('updated_at',0)}
                        for person in interaction['people']:
                            if person['missing_seconds']>.1 or not person['bbox']:continue
                            x,y=map(int,person['bbox'][:2]);cv2.putText(rendered,f"Session {person['session_id']} | {person['dwell_seconds']:.1f}s",(max(0,x),min(rendered.shape[0]-8,max(45,y+18))),0,.52,(255,255,255),1)

                    times.append(now); fps=(len(times)-1)/(times[-1]-times[0]) if len(times)>1 else 0.
                    cv2.rectangle(rendered,(0,0),(640,28),(20,25,30),-1)
                    cv2.putText(rendered,f'{session.name} | {fps:.1f} FPS | BPU {bpu_ms:.1f} ms | {rotation} deg',(8,20),cv2.FONT_HERSHEY_SIMPLEX,.54,(255,255,255),1)
                    ok,jpeg=cv2.imencode('.jpg',rendered,[cv2.IMWRITE_JPEG_QUALITY,self.args.quality])
                    if not ok: raise RuntimeError('JPEG encode failed')
                    done=time.monotonic(); processing_ms=(done-captured)*1000
                    with self.cv:
                        self.frames+=1; self.jpeg=jpeg.tobytes()
                        self.stats={'model':session.name,'frames':self.frames,'fps':fps,'bpu_ms':bpu_ms,'processing_ms':processing_ms,'detections':ds,'capture_id':last,'captured_monotonic':captured,'published_unix':time.time(),'published_monotonic':time.monotonic()}
                        row=dict(self.stats); self.samples.append(row); self.cv.notify_all()
                    logger.info(json.dumps(row))
            finally:
                session.close()
                with self.cv:self.interaction.reset('service_stopped');self.interaction_meta={}
                handler.close(); logger.removeHandler(handler)
        except Exception as e: self.fail(e)
    def status(self):
        with self.cv:
            rows=list(self.samples); out=dict(self.stats)
            out['recovery_events']=list(self.recovery_events)
            out.update(model=self.model_name,requested_model=self.requested_model,model_error=self.model_error,error=self.error,rotation=self.rotation,uptime_s=time.monotonic()-self.started,clients=self.clients)
        if rows:
            out['window_frames']=len(rows)
            for key in ['bpu_ms','processing_ms']:
                out[key+'_mean']=float(np.mean([r[key] for r in rows])); out[key+'_p95']=float(np.percentile([r[key] for r in rows],95))
            out['person_frames']=sum(any(d['name']=='person' for d in r['detections']) for r in rows)
        out['detection_scope']='人体姿态' if self.model_name=='tros-body' else '仅人数检测'
        out['frame_age_s']=max(0,time.time()-out['published_unix']) if out.get('published_unix') else None
        out['capture_age_s']=max(0,time.monotonic()-self.capture_time) if self.capture_id else None
        return out

class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*args): pass
    def reply(self,body,ctype='application/json',code=200,extra=None):
        self.send_response(code); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store')
        for key,value in (extra or {}).items(): self.send_header(key,str(value))
        self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        # Same-origin only, even when used through an SSH tunnel.
        origin=self.headers.get('Origin')
        if origin and origin!='http://'+self.headers.get('Host',''): self.reply(b'{}',code=403); return
        if self.path.startswith('/model?'):
            from urllib.parse import parse_qs,urlparse
            name=parse_qs(urlparse(self.path).query).get('name',[''])[0]
            if name not in MODEL_OPTIONS:self.reply(b'{"error":"unsupported model"}',code=400);return
            with self.server.pipeline.cv:
                self.server.pipeline.requested_model=name;self.server.pipeline.model_request_generation+=1
            self.reply(b'{"ok":true}');return
        if self.path!='/rotate':self.reply(b'{}',code=404);return
        with self.server.pipeline.cv: self.server.pipeline.rotation=180-self.server.pipeline.rotation
        self.reply(b'{"ok":true}')
    def do_GET(self):
        p=self.server.pipeline; path=self.path.split('?')[0]
        if path in ('/health','/health/status','/health/report') and not self.server.health.allow_read():self.reply(b'{"error":"rate_limited"}',code=429,extra={'Retry-After':2});return
        if path=='/health':self.reply(Path(__file__).with_name('health.html').read_bytes(),'text/html; charset=utf-8');return
        if path in ('/health/status','/health/report'):self.reply(json.dumps(self.server.health.read(),ensure_ascii=False).encode());return
        if path=='/': self.reply(PAGE.encode(),'text/html; charset=utf-8'); return
        if path in ['/comparison','/inventory','/interaction-report']:
            file=Path(__file__).parent/{'/comparison':'comparison.html','/inventory':'inventory.html','/interaction-report':'interaction-report.html'}[path]
            if not file.is_file():self.reply('报告正在生成'.encode(),'text/plain; charset=utf-8',503);return
            self.reply(file.read_bytes(),'text/html; charset=utf-8');return
        if path in ['/interaction','/events']:
            from urllib.parse import urlparse,parse_qs
            with p.cv:
                if path=='/events':
                    try:data=p.interaction.events_after(int(parse_qs(urlparse(self.path).query).get('after',['0'])[0]))
                    except ValueError:self.reply(b'{"error":"after must be a nonnegative integer"}',code=400);return
                else:
                    data=p.interaction.snapshot(time.monotonic());data.update(p.interaction_meta)
                    data.update(active=p.model_name=='tros-body',model=p.model_name)
                    data['stale']=time.time()-data.get('updated_at',0)>2
                data['server_instance']=p.instance_id
            self.reply(json.dumps(data).encode());return
        if path=='/status':
            data=p.status()
            link=getattr(self.server,'wireless',None)
            data['wireless']=link.status() if link else {'status':'DISABLED','esp_online':False}
            self.reply(json.dumps(data).encode()); return
        if path=='/raw.jpg':
            with p.cv:
                frame=p.frame.copy() if p.frame is not None else None; rotation=p.rotation;raw_captured=p.capture_time;raw_id=p.capture_id
            if frame is None or time.monotonic()-raw_captured>2: self.reply(b'', 'image/jpeg',503); return
            if rotation==180: frame=cv2.rotate(frame,cv2.ROTATE_180)
            ok,data=cv2.imencode('.jpg',frame,[cv2.IMWRITE_JPEG_QUALITY,90])
            self.reply(data.tobytes() if ok else b'', 'image/jpeg',200 if ok else 503,{'X-Capture-Id':raw_id,'X-Capture-Monotonic':raw_captured}); return
        if path=='/snapshot.jpg':
            with p.cv:
                data=p.jpeg; captured=p.stats.get('captured_monotonic',time.monotonic())
            self.reply(data or b'', 'image/jpeg',200 if data else 503,{'X-Capture-To-Send-Ms':(time.monotonic()-captured)*1000}); return
        if path!='/stream.mjpg': self.reply(b'{}',code=404); return
        self.send_response(200); self.send_header('Content-Type','multipart/x-mixed-replace; boundary=frame'); self.send_header('Cache-Control','no-store'); self.end_headers()
        self.connection.settimeout(5); last=-1
        with p.cv: p.clients+=1
        try:
            while not p.stop.is_set():
                with p.cv:
                    p.cv.wait_for(lambda:p.stop.is_set() or p.frames!=last and p.jpeg is not None,timeout=3)
                    if p.stop.is_set(): break
                    if p.frames==last or p.jpeg is None: continue
                    data=p.jpeg; last=p.frames
                self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '+str(len(data)).encode()+b'\r\n\r\n'+data+b'\r\n'); self.wfile.flush()
        except (BrokenPipeError,ConnectionResetError,TimeoutError): pass
        finally:
            with p.cv: p.clients-=1

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--port',type=int,default=8080); ap.add_argument('--rotate',type=int,choices=[0,180],default=0); ap.add_argument('--quality',type=int,default=75); ap.add_argument('--output',default='logs/live'); ap.add_argument('--wireless-key'); ap.add_argument('--model',default='yolov5',choices=list(MODEL_OPTIONS)); args=ap.parse_args()
    Path(args.output).mkdir(parents=True,exist_ok=True)
    pipeline=Pipeline(args); server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler); server.daemon_threads=True; server.pipeline=pipeline
    pipeline.requested_model=args.model
    if args.wireless_key:
        from wireless_link import WirelessLink
        server.wireless=WirelessLink(pipeline,args.wireless_key);server.wireless.thread.start()
    def health_snapshot():
        data=pipeline.status();data['wireless']=server.wireless.status() if getattr(server,'wireless',None) else {}
        with pipeline.cv:
            captured=pipeline.capture_time;extra={'raw_hands':len(pipeline.interaction_meta.get('hands',[]))}
        return data,captured,extra
    server.health=HealthMonitor(health_snapshot,pipeline.health_directory);server.health.start()
    def stop(*_):
        pipeline.stop.set()
        with pipeline.cv: pipeline.cv.notify_all()
        threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,stop); signal.signal(signal.SIGINT,stop)
    workers=[threading.Thread(target=pipeline.capture,daemon=True),threading.Thread(target=pipeline.process,daemon=True)]
    for t in workers:t.start()
    print(f'HTTP http://127.0.0.1:{args.port}',flush=True)
    # Exit the web server if the capture or inference thread fails.
    threading.Thread(target=lambda:(pipeline.stop.wait(),server.shutdown()),daemon=True).start()
    try: server.serve_forever(poll_interval=.25)
    finally:
        pipeline.stop.set();server.health.close(); server.server_close()
        for t in workers:t.join(timeout=25)
        (Path(args.output)/'final-status.json').write_text(json.dumps(pipeline.status(),indent=2))
        pipeline.recovery_handler.close();pipeline.recovery_logger.removeHandler(pipeline.recovery_handler)
        if pipeline.error:raise SystemExit(1)
if __name__=='__main__':main()
