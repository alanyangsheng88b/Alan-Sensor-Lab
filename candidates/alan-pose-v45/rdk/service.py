#!/usr/bin/env python3
"""Opt-in independent V4.5 sidecar; shadow mode never binds/sends to ESP."""
import argparse
import copy
from collections import deque
import json
import os
from pathlib import Path
import queue
import signal
import socket
import sqlite3
import threading
import uuid
import unicodedata
import time

from actions import SceneActions, distance, sequence_features
from control import Lease, REQUEST, REPLY, decode, encode, request_digest
from reid import AppearanceReID
from source import Source
from store import Store, dumps
from reliable import ReliableJobs
from pose_stream import PoseStream


class Controller:
    def __init__(self, store, model=None):
        self.store = store
        self.model_error = None
        try:
            self.reid = AppearanceReID(store, model_path=model)
        except Exception as exc:
            self.model_error = 'ONNX unavailable; appearance baseline: '+type(exc).__name__
            self.reid = AppearanceReID(store)
        self.actions = SceneActions(store)
        self.people = {}
        self.targets = {}
        self.jobs = ReliableJobs(store)
        self.stamp = 0.
        self.action = {'label': '识别中', 'status': 'insufficient_samples', 'confidence': 0.}
        self.error = None
        charset = Path(__file__).with_name('display-characters.json')
        self.characters = set(json.loads(charset.read_text())['symbols']) if charset.exists() else None
        store.db.execute('CREATE TABLE IF NOT EXISTS control_requests(session TEXT NOT NULL, id TEXT NOT NULL, digest TEXT NOT NULL, response TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(session,id))')

    def state(self, offset=0):
        fresh = time.monotonic()-self.stamp <= .8
        people = [dict(track_id=k, name=v.get('name') or '#'+str(k), profile_id=v.get('profile_id'), target=self.targets.get(k,{}).get('token'))
                  for k, v in sorted(self.people.items())] if fresh else []
        people = people[:64]
        learning = self.actions.teaching
        action = dict(self.action) if fresh else {'label': '识别中', 'status': 'source_stale', 'confidence': 0.}
        # State stays under a single UDP datagram even with UTF-8 labels.
        if type(offset) is not int or offset < 0 or offset > 120:
            raise ValueError('invalid state offset')
        if offset >= len(people):
            offset = 0
        return {'people': people[offset:offset+4], 'truncated': max(0, len(people)-4),
                'next_offset': offset+4 if offset+4 < len(people) else 0, 'action': action,
                'learning': {'active': learning is not None, 'label': learning['label'] if learning else ''},
                'source_fresh': fresh, 'error': self.error or self.model_error}

    def dispatch(self, op, a):
        if not isinstance(a, dict):
            raise ValueError('args must be object')
        for k in ('name', 'label'):
            if k in a:
                if (not isinstance(a[k], str) or not a[k].strip() or len(a[k]) > (12 if k=='name' else 16)
                        or any(unicodedata.category(c).startswith('C') for c in a[k])):
                    raise ValueError('invalid_text')
                a[k].encode('utf-8', errors='strict')
        if op != 'state.get':
            size = sum(p.stat().st_size for p in Path(self.store.path).parent.glob(Path(self.store.path).name+'*') if p.is_file())
            if size > 128*1024*1024:
                raise ValueError('database quota reached; export and archive first')
        def number(k):
            v = a[k]
            if type(v) is not int or not 0 <= v <= 0xffffffff:
                raise ValueError(k+' must be uint32')
            return v
        if op == 'state.get':
            return self.state()
        if op in ('identity.name', 'identity.reject'):
            tid = number('track_id')
            if time.monotonic()-self.stamp > .8 or tid not in self.people:
                raise ValueError('person no longer visible')
            appearance = self.reid.tracks.get(str(tid))
            if appearance is None or time.monotonic()-appearance.get('now', -99) > 2:
                raise ValueError('fresh appearance required')
        if op == 'identity.name':
            result = self.reid.name(tid, a['name'])
            if str(a['name']).strip() == '0':
                self.people[tid].update(name='#'+str(tid), profile_id=None)
            else:
                self.people[tid] = dict(self.people[tid], **result)
            return result
        if op == 'identity.reject':
            tid = number('track_id')
            result = self.reid.reject(tid)
            if tid in self.people:
                self.people[tid].update(name='#'+str(tid), profile_id=None)
            return result
        if op == 'identity.rename':
            result = self.reid.rename(number('profile_id'), a['name'])
            for v in self.people.values():
                if v.get('profile_id') == result['profile_id']:
                    v['name'] = result['name']
            return result
        if op == 'identity.merge':
            return self.reid.merge(number('source_id'), number('target_id'))
        if op == 'identity.delete':
            pid = number('profile_id')
            result = self.reid.delete(pid)
            for tid, v in self.people.items():
                if v.get('profile_id') == pid:
                    v.update(name='#'+str(tid), profile_id=None)
            return result
        if op == 'action.start':
            if time.monotonic()-self.stamp > .8:
                raise ValueError('fresh scene required')
            if a['label'].strip() == '0':
                result = self.actions.reject()
                self.action = {'label': '识别中', 'status': 'negative_feedback', 'confidence': 0.}
                return result
            return self.actions.start(a['label'])
        if op == 'action.stop':
            return self.actions.stop()
        if op == 'action.reject':
            result = self.actions.reject()
            self.action = {'label': '识别中', 'status': 'negative_feedback', 'confidence': 0.}
            return result
        if op == 'action.invalidate':
            return self.actions.invalidate(number('sample_id'))
        if op == 'action.rollback':
            return self.actions.rollback(number('version'))
        raise ValueError('unsupported operation')

    def bind_visible(self, visible, instance, now=None):
        """An opaque observation generation prevents reusing an old #ID selection."""
        now = time.monotonic() if now is None else now
        for tid in visible:
            old = self.targets.get(tid)
            if old is None or old['instance'] != instance or now-old['seen'] > 1.5:
                self.targets[tid] = dict(token=uuid.uuid4().hex[:16],instance=instance,seen=now)
                self.reid.tracks.pop(str(tid),None)
                if tid in self.people:
                    self.people[tid] = {'name':'#'+str(tid),'profile_id':None}
                self.reid.claims = {p:v for p,v in self.reid.claims.items() if v[0]!=str(tid)}
            else:
                old['seen'] = now
        self.targets = {tid:v for tid,v in self.targets.items() if tid in visible}

    def submit(self, session, rid, payload):
        """Network thread: durable admission only, never executes model/learning."""
        op, args = payload.get('op'), payload.get('args', {})
        if not isinstance(args,dict):
            return dict(ok=False,status='rejected',final=True,result={'reason':'invalid_args'})
        if op == 'state.get':
            try:
                return dict(ok=True,status='state',final=True,result=self.state(args.get('offset',0)))
            except (ValueError,RuntimeError):
                return dict(ok=False,status='rejected',final=True,result={})
        if op == 'request.get':
            query = args.get('request_id','')
            try:
                if len(query)!=32 or len(bytes.fromhex(query))!=16: raise ValueError()
            except (TypeError,ValueError):
                return dict(ok=False,status='rejected',final=True,result={'reason':'invalid_request_id'})
            return self.jobs.lookup(query)
        if op not in {'identity.name','identity.reject','identity.rename','identity.delete','identity.merge',
                      'action.start','action.stop','action.reject','action.invalidate','action.rollback'}:
            return dict(ok=False,status='rejected',final=True,result={'reason':'unsupported_operation'})
        # Check idempotency before checking a now-expired target binding.
        existing = self.store.rows('SELECT digest,response FROM reliable_jobs WHERE id=?',(rid,))
        if existing:
            return self.jobs.accept(rid,payload)
        target = None
        if op in ('identity.name','identity.reject'):
            tid = args.get('track_id')
            current = self.targets.get(tid) if type(tid) is int else None
            if not current or args.get('target') != current['token'] or time.monotonic()-current['seen']>1.5:
                # Durable refusal is also idempotent, without binding to a later person.
                target = {'invalid':True}
            else:
                target = dict(track_id=tid,token=current['token'])
        try:
            return self.jobs.accept(rid,payload,target)
        except (sqlite3.Error,ValueError):
            return dict(ok=False,status='storage_unavailable',final=True,result={})

    def advance(self):
        """Vision worker: commit side effects and final result in ONE transaction."""
        for row in self.jobs.pending():
            payload, target = json.loads(row['payload']), json.loads(row['target'])
            state = copy.deepcopy((self.reid.tracks,self.reid.claims,self.people,self.action,
                                   self.actions.teaching,self.actions.current,self.actions.last_result))
            try:
                with self.store.transaction():
                    if target:
                        current = self.targets.get(target.get('track_id'))
                        if target.get('invalid') or not current or current['token']!=target['token']:
                            raise ValueError('target_changed; reopen person')
                        if time.monotonic()-current['seen']>1.5:
                            raise ValueError('person no longer visible')
                        if time.time()-row['created']>60:
                            raise ValueError('appearance_collection_expired')
                        appearance = self.reid.enrollment_status(target['track_id'],now=time.monotonic())
                        if payload['op']=='identity.name' and str(payload.get('args',{}).get('name','')).strip()!='0' and appearance['status']!='ready':
                            self.jobs.finish(row['id'],dict(ok=True,status='collecting_features',result=appearance),False)
                            continue
                    with self.store.transaction():
                        result = self.dispatch(payload['op'],payload.get('args',{}))
                    response = dict(ok=True,status=result.get('status','applied'),result=result)
                    self.jobs.finish(row['id'],response)
            except (ValueError,KeyError,TypeError) as exc:
                (self.reid.tracks,self.reid.claims,self.people,self.action,
                 self.actions.teaching,self.actions.current,self.actions.last_result)=state
                with self.store.transaction():
                    self.jobs.finish(row['id'],dict(ok=False,status='rejected',result={'reason':str(exc)[:96]}))
            except sqlite3.Error:
                (self.reid.tracks,self.reid.claims,self.people,self.action,
                 self.actions.teaching,self.actions.current,self.actions.last_result)=state
                # Keep pending on storage failure; never emit success before commit.
                break
            except Exception:
                (self.reid.tracks,self.reid.claims,self.people,self.action,
                 self.actions.teaching,self.actions.current,self.actions.last_result)=state
                with self.store.transaction():
                    self.jobs.finish(row['id'],dict(ok=False,status='processing_failed',result={'reason':'internal_processing_failure'}))

    def observe_frame(self, frame):
        result = self.actions.observe(frame)
        # Preserve V3 rule behaviour until the first teaching sample exists.
        # Once custom learning starts, inadequate matches stay explicitly unknown.
        if (result.get('status') == 'unknown' and self.actions.teaching is None
                and not self.store.rows('SELECT id FROM action_samples LIMIT 1')
                and frame.get('baseline_valid') and len(self.actions.ring) >= 6):
            label = frame.get('baseline_label', '识别中')
            feat = sequence_features(list(self.actions.ring)[-15:])
            ts = frame['timestamp']
            negatives = self.store.rows('SELECT features FROM action_feedback WHERE label=? AND created>=? AND created<=?', (label, ts-300, ts))
            if not any(distance(feat, json.loads(r['features'])) < self.actions.threshold for r in negatives):
                self.actions.last_result = (label, feat, ts)
                result = {'label': label, 'confidence': None, 'status': 'baseline_rule'}
        self.action = result
        return result

    def request(self, session, rid, payload):
        if payload.get('op') == 'state.get':
            return self._request(session, rid, payload)
        # Database/savepoint failure must not leave an enrolled in-memory ghost.
        state = copy.deepcopy((self.reid.tracks, self.reid.claims, self.people, self.action,
                               self.actions.teaching, self.actions.current, self.actions.last_result))
        try:
            response = self._request(session, rid, payload)
        except sqlite3.Error:
            response = {'ok': False, 'status': 'storage_unavailable', 'result': {}}
        if not response['ok']:
            (self.reid.tracks, self.reid.claims, self.people, self.action,
             self.actions.teaching, self.actions.current, self.actions.last_result) = state
        return response

    def _request(self, session, rid, payload):
        op, args = payload.get('op'), payload.get('args', {})
        digest = request_digest(payload)
        if op == 'state.get':
            if not isinstance(args, dict):
                return {'ok': False, 'status': 'rejected', 'result': {}}
            try:
                return {'ok': True, 'status': 'state', 'result': self.state(args.get('offset', 0))}
            except ValueError:
                return {'ok': False, 'status': 'rejected', 'result': {}}
        with self.store.transaction() as db:
            row = db.execute('SELECT digest,response FROM control_requests WHERE session=? AND id=?', (session, rid)).fetchone()
            if row:
                if row['digest'] != digest:
                    return {'ok': False, 'status': 'request_id_conflict', 'result': {}}
                return json.loads(row['response'])
            try:
                with self.store.transaction():
                    result = self.dispatch(op, args)
                response = {'ok': True, 'status': result.get('status', 'applied'), 'result': result}
            except (ValueError, KeyError, TypeError) as exc:
                response = {'ok': False, 'status': 'rejected', 'result': {'reason': str(exc)[:96]}}
            db.execute('INSERT INTO control_requests VALUES(?,?,?,?,?)', (session, rid, digest, dumps(response), time.time()))
            # No unbounded ledger growth; retained for 7 days, at most 4096 commands.
            db.execute('DELETE FROM control_requests WHERE created<?', (time.time()-7*86400,))
            db.execute('DELETE FROM control_requests WHERE rowid IN (SELECT rowid FROM control_requests ORDER BY created DESC LIMIT -1 OFFSET 4096)')
            return response


class ControlSocket(threading.Thread):
    def __init__(self, key, incoming, stop, handler=None):
        super().__init__(name='v45-control', daemon=True)
        self.key, self.incoming, self.stop = key, incoming, stop
        self.handler = handler
        self.outgoing = queue.Queue(maxsize=16)
        self.lease, self.lock = Lease(), threading.Lock()
        self.error = None

    def authorize(self, status):
        with self.lock:
            self.lease.refresh(status, time.monotonic())

    def run(self):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.bind(('', 37868))
                sock.settimeout(.05)
                bucket, updated = 8., time.monotonic()
                while not self.stop.is_set():
                    try:
                        data, addr = sock.recvfrom(1201)
                        now = time.monotonic()
                        bucket = min(8., bucket+(now-updated)*8)
                        updated = now
                        kind, session, rid, payload = decode(data, self.key)
                        with self.lock:
                            accepted = self.lease.accepts(addr, session, now)
                        if kind == REQUEST and accepted and bucket >= 1:
                            bucket -= 1
                            if self.handler:
                                response = self.handler(session,rid,payload)
                                # A slow fsync must not reply using an expired peer lease.
                                with self.lock:
                                    still_accepted = self.lease.accepts(addr,session,time.monotonic())
                                if still_accepted:
                                    sock.sendto(encode(REPLY,session,rid,response,self.key),addr)
                            else:
                                self.incoming.put_nowait((addr, session, rid, payload))
                    except (ValueError, TypeError, KeyError, queue.Full, sqlite3.Error, socket.timeout):
                        pass
                    try:
                        addr, session, rid, response = self.outgoing.get_nowait()
                        with self.lock:
                            accepted = self.lease.accepts(addr, session, time.monotonic())
                        if accepted:
                            try:
                                data = encode(REPLY, session, rid, response, self.key)
                            except ValueError:
                                data = encode(REPLY, session, rid, {'ok': False, 'status': 'reply_too_large', 'result': {}}, self.key)
                            sock.sendto(data, addr)
                    except queue.Empty:
                        pass
        except OSError as exc:
            self.error = str(exc)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--database', required=True)
    ap.add_argument('--evidence', required=True)
    ap.add_argument('--url', default='http://127.0.0.1:8080')
    ap.add_argument('--seconds', type=float, default=0)
    ap.add_argument('--enable-control', action='store_true', help='explicit deployment only; disabled in shadow')
    ap.add_argument('--enable-pose59', action='store_true', help='explicit deployment only; default shadow plans never transmit')
    ap.add_argument('--key-file')
    ap.add_argument('--model')
    a = ap.parse_args()
    if a.enable_control and not a.key_file:
        ap.error('--enable-control requires existing --key-file')
    if a.enable_pose59 and not (a.enable_control and a.key_file):
        ap.error('--enable-pose59 requires explicitly enabled authenticated control')
    # Separate database, restricted files, modest priority and OpenCV single-thread.
    os.umask(0o077)
    try:
        os.nice(10)
    except OSError:
        pass
    import cv2
    cv2.setNumThreads(1)
    if hasattr(cv2, 'ocl'):
        cv2.ocl.setUseOpenCL(False)
    root = Path(a.database).resolve().parent
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if Path(a.database).resolve().name in ('radar.sqlite3', 'memory.sqlite3', 'scene.sqlite3'):
        ap.error('use a dedicated candidate database')
    store = Store(a.database)
    controller = Controller(store, a.model)
    source = Source(a.url)
    stop, incoming = threading.Event(), queue.Queue(maxsize=16)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    control = None
    if a.enable_control:
        key = bytes.fromhex(Path(a.key_file).read_text().strip())
        if len(key) != 32:
            raise ValueError('existing pairing key must be 32 bytes')
        control = ControlSocket(key, incoming, stop, handler=controller.submit)
        control.start()
    # Shadow uses a dummy key only to measure exact encoded packet sizes. It
    # never binds a pose socket or transmits to the production ESP.
    pose_stream = PoseStream(key if a.enable_control else b'\0'*32, stop, a.url, emit=a.enable_pose59)
    pose_stream.start()
    started = time.monotonic()
    errors, rows, costs = {}, [], deque(maxlen=1000)
    reid_costs, action_costs = deque(maxlen=256), deque(maxlen=256)
    reid_observations, crop_skips = 0, 0
    import resource
    cpu_start = resource.getrusage(resource.RUSAGE_SELF)
    samples, last_reid, last_state = 0, 0., 0.
    appearances = {}
    instance = None
    try:
        while not stop.is_set() and (a.seconds <= 0 or time.monotonic()-started < a.seconds):
            tick = time.monotonic()
            status = None;frame = None;meta = None
            try:
                status, frame, meta = source.sample()
                if meta.get('server_instance') != instance:
                    instance = meta.get('server_instance')
                    controller.targets.clear()
                    controller.reid.tracks.clear()
                    controller.reid.claims.clear()
                    controller.people.clear()
                    controller.actions.ring.clear()
                    controller.actions.history.clear()
                    controller.actions.last_timestamp = None
                    controller.actions.last_match = -float('inf')
                    controller.actions.last_result = None
                    controller.actions.current = {'label': '识别中', 'status': 'source_restart', 'confidence': 0.}
                    if controller.actions.teaching:
                        controller.actions.teaching['overflow'] = True
                    appearances.clear()
                if control:
                    control.authorize(status)
                if frame is not None:
                    samples += 1
                    controller.stamp = time.monotonic()
                    visible = {p['track_id'] for p in frame['people']}
                    controller.bind_visible(visible,instance)
                    controller.people = {tid: v for tid, v in controller.people.items() if tid in visible}
                    for tid in visible:
                        controller.people.setdefault(tid, {'name': '#'+str(tid), 'profile_id': None})
                        if tick-appearances.get(tid, -99) > 2:
                            controller.people[tid] = {'name': '#'+str(tid), 'profile_id': None}
                    try:
                        action_started = time.perf_counter()
                        controller.observe_frame(frame)
                        action_costs.append((time.perf_counter()-action_started)*1000)
                    except Exception as exc:
                        controller.action = {'label': '识别中', 'status': 'error', 'confidence': 0.}
                        errors['action'] = type(exc).__name__+': '+str(exc)[:96]
                    if tick-last_reid >= 1.:
                        last_reid = tick
                        try:
                            # Limit inference per tick; rotate through visible bodies.
                            crops = source.crops(meta)
                            if visible and not crops:
                                crop_skips += 1
                            ids = sorted(crops)
                            if ids:
                                pivot = (samples//2) % len(ids)
                                for tid in (ids[pivot:]+ids[:pivot])[:4]:
                                    if tid not in visible:
                                        continue
                                    reid_started = time.perf_counter()
                                    controller.people[tid] = controller.reid.observe(tid, crops[tid], tick)
                                    reid_costs.append((time.perf_counter()-reid_started)*1000)
                                    reid_observations += 1
                                    appearances[tid] = tick
                        except Exception as exc:
                            errors['reid'] = type(exc).__name__+': '+str(exc)[:96]
                    controller.error = None
            except Exception as exc:
                controller.error = type(exc).__name__+': '+str(exc)[:96]
                errors['source'] = controller.error
            try:
                addr, session, rid, payload = incoming.get_nowait()
                # Recheck lease at execution: queued work cannot outlive source trust.
                with control.lock:
                    accepted = control.lease.accepts(addr, session, time.monotonic())
                if accepted:
                    response = controller.request(session, rid, payload)
                    try:
                        control.outgoing.put_nowait((addr, session, rid, response))
                    except queue.Full:
                        pass
            except queue.Empty:
                pass
            except Exception as exc:
                errors['control'] = type(exc).__name__+': '+str(exc)[:96]
            try:
                controller.advance()
            except Exception as exc:
                errors['control_worker'] = type(exc).__name__+': '+str(exc)[:96]
            costs.append((time.monotonic()-tick)*1000)
            if control and control.error:
                errors['control_socket'] = control.error
                controller.error = 'control socket unavailable'
            if tick-last_state >= 1:
                last_state = tick
                rows.append({'elapsed_s': round(tick-started, 3), 'fps': status.get('fps') if status else None,
                             'bpu_ms': status.get('bpu_ms') if status else None,
                             'processing_ms': status.get('processing_ms') if status else None,
                             'ack_online': status.get('wireless', {}).get('esp_online') if status else None,
                             'people': len(controller.people), 'state': controller.state()})
                # A separate privacy-safe live heartbeat, never profile names/points.
                reasons={}
                for item in (frame or {}).get('hand_diagnostics',[]):
                    reason=item.get('reason','unknown');reasons[reason]=reasons.get(reason,0)+1
                counters=store.rows('SELECT COUNT(*) AS pending FROM reliable_jobs WHERE done=0')
                completed=store.rows('SELECT created,updated FROM reliable_jobs WHERE done=1 AND updated>=created ORDER BY updated DESC LIMIT 60')
                latencies=[(r['updated']-r['created'])*1000 for r in completed]
                heartbeat={'request_final_latency_ms_mean':sum(latencies)/len(latencies) if latencies else None,'request_final_latency_samples':len(latencies),'sampled_unix':time.time(),'version':'4.6','source_fresh':bool(meta and isinstance(meta.get('updated_at'),(int,float)) and 0<=time.time()-meta['updated_at']<=.6),
                           'hand_counts':(frame or {}).get('hand_counts',{}),'hand_reasons':reasons,
                           'pose59':pose_stream.report(),'pending_requests':counters[0]['pending'] if counters else None,
                           'teaching':bool(controller.actions.teaching),'reid_observations':reid_observations,
                           'control_bound':bool(control and not control.error)}
                health_file=Path(a.evidence).with_name('health.json')
                try:
                    temporary=health_file.with_suffix('.tmp');temporary.write_text(json.dumps(heartbeat)+'\n');temporary.chmod(0o600);temporary.replace(health_file)
                except OSError:
                    errors['health']='heartbeat_write_failed'
                # bounded diagnostics, no video, no keypoints outside SQLite teaching
                rows = rows[-600:]
            # >=200ms period, also at most 30% elapsed duty cycle.
            duration = time.monotonic()-tick
            stop.wait(max(0., .2-duration, duration*2.34))
    finally:
        stop.set()
        if control:
            control.join(timeout=1)
        pose_stream.join(timeout=2)
        import resource
        report = {'version': '4.6.0-rc1', 'shadow': not a.enable_control,
                  'control_bound': bool(control and not control.error), 'elapsed_s': time.monotonic()-started,
                  'samples': samples, 'errors': errors, 'rows': rows,
                  'loop_ms_mean': sum(costs)/len(costs) if costs else None,
                  'loop_ms_max': max(costs) if costs else None,
                  'reid_observations': reid_observations, 'reid_crop_skips': crop_skips,
                  'pose59': pose_stream.report(),
                  'reid_ms': list(reid_costs), 'action_ms': list(action_costs),
                  'worker_cpu_s': (resource.getrusage(resource.RUSAGE_SELF).ru_utime-cpu_start.ru_utime
                                   + resource.getrusage(resource.RUSAGE_SELF).ru_stime-cpu_start.ru_stime),
                  'resource': dict(zip(['user_s', 'system_s', 'maxrss'], [resource.getrusage(resource.RUSAGE_SELF).ru_utime, resource.getrusage(resource.RUSAGE_SELF).ru_stime, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss])),
                  'extractor': controller.reid.extractor,
                  'integrity': store.db.execute('PRAGMA integrity_check').fetchone()[0]}
        Path(a.evidence).write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
        store.close()


if __name__ == '__main__':
    main()
