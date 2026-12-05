"""Read-only, bounded health observer. Never opens a camera or recovers services."""
import json, os, shutil, socket, sqlite3, subprocess, threading, time
from collections import deque
from pathlib import Path


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and __import__('math').isfinite(value) else None


def classify(status, now, capture_time):
    """Explicit allowlist: never return detections, profile names, keys or errors."""
    capture_time=number(capture_time)
    published=number(status.get('published_unix'))
    capture_age=max(0,now-capture_time) if capture_time is not None and capture_time>0 else None
    wire=status.get('wireless') or {}
    ack_age=number(wire.get('ack_age_s'))
    camera='正常' if capture_age is not None and capture_age<2 else '故障'
    mono=number(status.get('published_monotonic'))
    fresh=(0<=now-mono<2) if mono is not None else (published is not None and 0<=time.time()-published<2)
    inference='正常' if status.get('model')=='tros-body' and fresh else '降级'
    wireless='正常' if wire.get('esp_online') and ack_age is not None and ack_age<3 else '故障'
    return {'camera':{'state':camera,'capture_id':number(status.get('capture_id')),'age_s':capture_age},
            'inference':{'state':inference,'model':status.get('model') if status.get('model') in ('tros-body','yolov5','yolov8','yolov10','yolov8-seg') else 'unknown',
                         'mode_label':'姿态检测' if inference=='正常' else '仅人数检测 / 姿态未就绪',
                         'frames':number(status.get('frames')),'fps':number(status.get('fps')),'bpu_ms':number(status.get('bpu_ms'))},
            'wireless':{'state':wireless,'ack_age_s':ack_age,'ack_seq':number(wire.get('last_ack_seq'))}}


class HealthMonitor:
    def __init__(self, snapshot, directory, period=2, system=None):
        self.snapshot=snapshot; self.directory=Path(directory); self.period=max(2,period)
        self.system=system or self.system_snapshot;self.lock=threading.Lock();self.stop_event=threading.Event()
        self.cache={'state':'检查中','modules':{},'events':[]};self.events=deque(maxlen=100)
        self.requests=deque(maxlen=20)
        self.previous={};self.previous_frame={};self.max_gap={};self.fault_since={};self.failures={}
        self.last_aux=0;self.aux={};self.cpu_previous=None;self.saved_recoveries=[]
        try:
            path=self.directory/'recovery.jsonl'
            if path.exists():
                with path.open('rb') as f:f.seek(max(0,path.stat().st_size-65536));lines=f.read().splitlines()[-100:]
                for line in lines:
                    try:self.saved_recoveries.append(json.loads(line))
                    except (ValueError,UnicodeError):pass
        except OSError:pass
        self.thread=threading.Thread(target=self.run,name='health-readonly',daemon=True)
        try:
            f=self.directory/'health-events.jsonl'
            if f.exists():
                with f.open('rb') as stream:stream.seek(max(0,f.stat().st_size-65536)); lines=stream.read().splitlines()[-100:]
                for line in lines:
                    try:self.events.append(json.loads(line))
                    except (ValueError,UnicodeError):pass
        except OSError:pass

    def start(self):self.thread.start()
    def close(self):self.stop_event.set();self.thread.join(timeout=3)
    def allow_read(self,now=None):
        now=time.monotonic() if now is None else now
        with self.lock:
            while self.requests and now-self.requests[0]>=2:self.requests.popleft()
            if len(self.requests)>=20:return False
            self.requests.append(now);return True

    def read(self):
        with self.lock:result=json.loads(json.dumps(self.cache))
        if time.time()-result.get("sampled_unix",0)>max(10,self.period*3):
            result["state"]="故障";result["observer_status"]="采样过期"
        return result

    def event(self,module,state,now):
        old=self.previous.get(module)
        if old==state:return
        self.previous[module]=state
        duration=None
        if state!='正常':
            if old=='正常' or old is None:self.fault_since[module]=time.monotonic();self.failures[module]=self.failures.get(module,0)+1
        else:
            began=self.fault_since.pop(module,None)
            if began is not None:duration=time.monotonic()-began
        row={'time':now,'module':module,'from':old,'state':state,'trigger':'freshness_or_availability','action':'observe_only','duration_s':duration}
        self.events.append(row)
        try:
            self.directory.mkdir(parents=True,exist_ok=True,mode=0o700)
            f=self.directory/'health-events.jsonl'
            if f.exists() and f.stat().st_size>262144:
                second=f.with_name('health-events.2.jsonl'); first=f.with_name('health-events.1.jsonl')
                if first.exists():first.replace(second)
                f.replace(first)
            fd=os.open(f,os.O_WRONLY|os.O_APPEND|os.O_CREAT,0o600)
            with os.fdopen(fd,'a') as stream:stream.write(json.dumps(row,ensure_ascii=False)+'\n')
        except OSError:pass

    def sample(self):
        now=time.monotonic(); wall=time.time()
        try:
            status,captured,extra=self.snapshot()
            now=time.monotonic(); wall=time.time()
            modules=classify(status,now,captured)
            # Only counters approved explicitly by the observer enter the report.
            hand={key:number((extra or {}).get(key)) for key in ['raw_hands','associated_hands','left_hands','right_hands','sent_people','sent_packets','esp_rendered_hands']}
            hand['state']='检查中' if hand['associated_hands'] is None else ('降级' if (hand['raw_hands'] or 0)>(hand['associated_hands'] or 0) else '正常')
            try:
                heartbeat=Path('/home/sunrise/digua-pose-v46/data/health.json')
                if heartbeat.exists() and heartbeat.stat().st_size<=65536:
                    h=json.loads(heartbeat.read_text())
                    if 0<=time.time()-h.get('sampled_unix',0)<3 and h.get('source_fresh'):
                        counts=h.get('hand_counts',{});pose=h.get('pose59',{})
                        for target,source in [('raw_hands','raw'),('associated_hands','associated'),('left_hands','left'),('right_hands','right')]:hand[target]=number(counts.get(source))
                        hand['sent_people']=number(pose.get('body_count'));hand['sent_packets']=number(pose.get('packets'));hand['sent_hand_people']=number(pose.get('hand_count'))
                        reasons=h.get('hand_reasons',{});allowed=['keypoint_count','nonfinite_coordinates','invalid_hand_wrist','no_valid_body_wrist','outside_wrist_radius','ambiguous_wrist','ambiguous_slot','duplicate_slot']
                        hand['rejected_reasons']={k:number(reasons[k]) for k in allowed if k in reasons}
                        hand['state']='检查中' if hand['associated_hands'] is None else ('降级' if (hand['raw_hands'] or 0)>(hand['associated_hands'] or 0) else '正常')
                        hand['display_verification']='未知：无ESP渲染遥测'
            except (OSError,ValueError,TypeError):pass
            hand['quality']='未知逐点置信度保持UNKNOWN'
            modules['hands']=hand
            bridge={'state':'检查中','diagnosis':'等待桥接诊断'}
            try:
                worker=Path(os.environ.get('DIGUA_RUNTIME_DIR','/run/digua-yolo'))/'tros-live/health.json'
                if worker.exists() and worker.stat().st_size<=65536:
                    h=json.loads(worker.read_text());age=time.time()-h.get('updated_at',0)
                    bridge={k:number(h.get(k)) for k in ['input_frames','output_frames','http_pull_ms','cycle_ms','input_overruns','ros_spins_last_cycle','pending_bodies','images','inflight','expired_inputs','late_results_dropped']}
                    bridge['age_s']=max(0,age);bridge['nodes_alive']=[x if isinstance(x,bool) else None for x in h.get('nodes_alive',[])[:3]]
                    bridge['state']='正常' if 0<=age<3 and all(x is True for x in bridge['nodes_alive']) and len(bridge['nodes_alive'])==3 else '故障'
                    bridge['diagnosis']='原生节点退出' if False in bridge['nodes_alive'] else ('桥接输入或回调停止' if age>=3 else '新帧正在推进')
            except (OSError,ValueError,TypeError):bridge={'state':'故障','diagnosis':'桥接诊断不可读'}
            modules['tros_bridge']=bridge

            for name,value in [('camera',number(status.get('capture_id'))),('inference',number(status.get('frames'))),('tros_bridge',number(bridge.get('output_frames')))]:
                if value is None:continue
                old=self.previous_frame.get(name)
                if old is None or value!=old[0]:
                    gap=now-old[1] if old is not None else 0
                    self.max_gap[name]=max(self.max_gap.get(name,0),gap);self.previous_frame[name]=(value,now)
                else:
                    gap=now-old[1]
                    if gap>2:
                        modules[name]['state']='故障'
                        if name=='tros_bridge':modules[name]['diagnosis']='输出帧未推进'
                modules[name]['max_observed_gap_s']=self.max_gap.get(name,0)
                modules[name]['observed_stall_s']=max(0,now-self.previous_frame[name][1])
            if now-self.last_aux>=30 or not self.aux:
                self.aux=self.system();self.last_aux=now
            warnings=[]
            if (number(self.aux.get('temperature_c')) or 0)>=80:warnings.append('温度偏高（观测阈值80℃）')
            mem=number(self.aux.get('memory_available_bytes'));disk=number(self.aux.get('disk_free_bytes'))
            if mem is not None and mem<100*1024*1024:warnings.append('可用内存不足100MiB')
            if disk is not None and disk<128*1024*1024:warnings.append('可用存储不足128MiB')
            modules['system']={'state':'降级' if warnings else ('正常' if mem is not None and disk is not None else '检查中'),'warnings':warnings}
            for name,item in modules.items():self.event(name,item['state'],wall)
            states=[x['state'] for x in modules.values()]
            state='故障' if '故障' in states else '降级' if '降级' in states else '正常' if '检查中' not in states else '降级'
            recoveries=[];seen=set()
            allowed_actions={'camera_read_failed','camera_stream_lost','camera_reopening','camera_recovered','camera_reconnect_limit','camera_open_failed','tros_local_retry','tros_recovered','tros_source_failure','yolov5_fallback'}
            for row in (self.saved_recoveries+status.get('recovery_events',[]))[-200:]:
                if not isinstance(row,dict) or row.get('module') not in ('camera','tros') or row.get('action') not in allowed_actions or row.get('result') not in ('attempt','failed','success'):continue
                clean={k:row[k] for k in ['module','action','result']};clean['time']=number(row.get('time'));clean['duration_s']=number(row.get('duration_s'));signature=(clean['time'],clean['module'],clean['action'],clean['result'])
                if signature not in seen:recoveries.append(clean);seen.add(signature)
            recoveries=recoveries[-100:]
            result={'state':state,'sampled_unix':wall,'period_s':self.period,'system':self.aux,'modules':modules,'fault_counts':dict(self.failures),'events':list(self.events),'recoveries':recoveries,'read_only':True,'limits':{'physical_esp_rendering':'无固件遥测则未知','sampling_gap':'采样间隔非每帧精确间隔','recovery':'仅观察，不自动操作设备'}}
        except Exception:
            result={'state':'故障','sampled_unix':wall,'modules':{},'error_code':'observer_snapshot_failed','events':list(self.events),'read_only':True}
        with self.lock:self.cache=result
        return result

    def run(self):
        while not self.stop_event.is_set():self.sample();self.stop_event.wait(self.period)

    def system_snapshot(self):
        out={}
        try:
            out['uptime_s']=float(Path('/proc/uptime').read_text().split()[0])
            fields=[int(x) for x in Path('/proc/stat').read_text().splitlines()[0].split()[1:]]
            current=(sum(fields[:8]),fields[3]+fields[4]);prior=self.cpu_previous;self.cpu_previous=current
            out['cpu_percent']=100*(1-(current[1]-prior[1])/(current[0]-prior[0])) if prior and current[0]>prior[0] else None
            mem={x.split(':')[0]:int(x.split()[1])*1024 for x in Path('/proc/meminfo').read_text().splitlines() if ':' in x}
            out['memory_total_bytes']=mem.get('MemTotal');out['memory_available_bytes']=mem.get('MemAvailable')
            out['temperature_c']=float(Path('/sys/class/thermal/thermal_zone0/temp').read_text())/1000
        except (OSError,ValueError):pass
        disk=shutil.disk_usage(self.directory if self.directory.exists() else '/');out['disk_free_bytes']=disk.free;out['disk_total_bytes']=disk.total
        for args,key in [(['ip','-j','-4','addr','show'],'interfaces'),(['iwgetid','-r'],'wifi_ssid')]:
            try:
                p=subprocess.run(args,capture_output=True,text=True,timeout=.5)
                if not p.returncode:
                    if key=='interfaces':out[key]=[{'name':i['ifname'],'addresses':[a['local'] for a in i.get('addr_info',[])]} for i in json.loads(p.stdout)]
                    else:out[key]=p.stdout.strip()[:64]
            except (OSError,ValueError,subprocess.SubprocessError):pass
        out['sidecars']={}
        for version in ('v45','v46'):
            name='digua-pose-'+version+'.service'
            try:
                p=subprocess.run(['systemctl','show',name,'-p','ActiveState','-p','MainPID','-p','NRestarts'],capture_output=True,text=True,timeout=.5)
                out['sidecars'][version]=dict(x.split('=',1) for x in p.stdout.splitlines() if '=' in x)
                heartbeat=Path('/home/sunrise/digua-pose-'+version+'/data/health.json')
                if heartbeat.exists() and heartbeat.stat().st_size<=65536:
                    h=json.loads(heartbeat.read_text());out['sidecars'][version]['heartbeat_age_s']=max(0,time.time()-h.get('sampled_unix',0))
                    out['sidecars'][version]['pending_requests']=number(h.get('pending_requests'))
                    out['sidecars'][version]['reid_observations']=number(h.get('reid_observations'))
                    out['sidecars'][version]['request_final_latency_ms_mean']=number(h.get('request_final_latency_ms_mean'))
                    out['sidecars'][version]['latency_note']='RDK最终结果处理时间，含失败；不是ESP端到端往返'
                    out['sidecars'][version]['teaching']=h.get('teaching') is True
                    counts=h.get('hand_counts',{});out['sidecars'][version]['hand_counts']={k:number(counts.get(k)) for k in ['raw','associated','left','right']}
                    pose=h.get('pose59',{});out['sidecars'][version]['pose59']={k:number(pose.get(k)) for k in ['bytes','packets','body_count','body_source','hand_count','hand_source','budgetdrops']}
                    reasons=h.get('hand_reasons',{});allowed=['associated','keypoint_count','nonfinite_coordinates','invalid_hand_wrist','no_valid_body_wrist','outside_wrist_radius','ambiguous_wrist','ambiguous_slot','duplicate_slot'];out['sidecars'][version]['hand_reasons']={k:number(reasons[k]) for k in allowed if k in reasons}
                dbpath=Path('/home/sunrise/digua-pose-'+version+'/data/candidate.sqlite3')
                if dbpath.exists():
                    db=sqlite3.connect('file:'+str(dbpath)+'?mode=ro',uri=True,timeout=.05)
                    deadline=time.monotonic()+.05;db.set_progress_handler(lambda:int(time.monotonic()>deadline),1000)
                    try:
                        out['sidecars'][version]['sqlite_integrity']=db.execute('pragma quick_check(1)').fetchone()[0]
                        exists=db.execute("select count(*) from sqlite_master where name='reliable_jobs'").fetchone()[0]
                        if exists:out['sidecars'][version]['pending_requests']=db.execute('select count(*) from reliable_jobs where done=0').fetchone()[0]
                    finally:db.close()
            except (OSError,ValueError,sqlite3.Error,subprocess.SubprocessError):out['sidecars'][version]={'status':'unknown'}
        return out
