"""Bounded, ROS-independent person sessions and confirmed gesture events."""
from collections import deque
import math
import time


class PersonInteraction:
    def __init__(self, miss_timeout=1.5, gesture_frames=3, gesture_cooldown=2.0,
                 max_sessions=64, max_events=256, gesture_min_confidence=.9):
        if miss_timeout < 0 or gesture_frames < 1 or gesture_cooldown < 0:
            raise ValueError('invalid timing/confirmation configuration')
        if max_sessions < 1 or max_events < 1:
            raise ValueError('capacities must be positive')
        if not 0<=gesture_min_confidence<=1:raise ValueError('invalid event confidence')
        self.gesture_min_confidence=gesture_min_confidence
        self.miss_timeout = miss_timeout
        self.gesture_frames = gesture_frames
        self.gesture_cooldown = gesture_cooldown
        self.max_sessions = max_sessions
        self.sessions = {}
        self.events = deque(maxlen=max_events)
        self.next_session = 1
        self.next_event = 1
        self.last_now = None

    def _now(self, now):
        now = time.monotonic() if now is None else float(now)
        if not math.isfinite(now) or (self.last_now is not None and now < self.last_now):
            raise ValueError('time must be finite and monotonic')
        self.last_now = now
        return now

    @staticmethod
    def _key(value):
        # Never merge an integer tracker ID with a string tracker ID.
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            return None
        if isinstance(value, str) and len(value) > 128:
            return None
        return (type(value).__name__, value)

    def _emit(self, kind, session, now, **extra):
        event = dict(id=self.next_event, schema_version=1, type=kind,
                     time_monotonic=now, session_id=session['session_id'],
                     track_id=session['track_id'], **extra)
        self.next_event += 1
        self.events.append(event)

    def _leave(self, key, now, reason):
        session = self.sessions.pop(key)
        self._emit('leave', session, now, reason=reason,
                   dwell_seconds=max(0, session['last_seen'] - session['entered_at']))

    def update(self, detections=(), gestures=(), now=None):
        """Call once per frame, including empty frames; returns a fresh snapshot."""
        now = self._now(now)
        for key, session in list(self.sessions.items()):
            if now - session['last_seen'] > self.miss_timeout:
                self._leave(key, now, 'timeout')
        seen = set()
        for detection in detections:
            key = self._key(detection.get('track_id'))
            if key is None or key in seen:
                continue
            seen.add(key)
            session = self.sessions.get(key)
            if session is None:
                if len(self.sessions) >= self.max_sessions:
                    # Do not evict a still-active person to accommodate tracker noise.
                    continue
                session = dict(session_id=self.next_session, track_id=detection['track_id'],
                               entered_at=now, last_seen=now, bbox=None, score=None,
                               candidate=None, confirmations=0, last_gesture_at=None)
                self.next_session += 1
                self.sessions[key] = session
                self._emit('enter', session, now)
            session['last_seen'] = now
            bbox = detection.get('bbox')
            session['bbox'] = list(bbox[:4]) if isinstance(bbox, (list, tuple)) else None
            session['score'] = detection.get('score')
        # One candidate per person per frame: highest-confidence gesture wins.
        candidates = {}
        for gesture in gestures:
            key = self._key(gesture.get('person_id', gesture.get('track_id')))
            label = gesture.get('label')
            confidence = gesture.get('confidence', 0)
            if key not in seen or key not in self.sessions or not isinstance(label, str) or not label or label in ['Unknown','Background']:
                continue
            if not isinstance(confidence, (float, int)) or not math.isfinite(confidence) or not self.gesture_min_confidence<=confidence<=1:
                continue
            if key not in candidates or confidence > candidates[key].get('confidence', 0):
                candidates[key] = gesture
        for key, session in self.sessions.items():
            gesture = candidates.get(key)
            if gesture is None:
                session['candidate'], session['confirmations'] = None, 0
                continue
            label = gesture['label'][:128]
            if session['candidate'] == label:
                session['confirmations'] = min(self.gesture_frames, session['confirmations'] + 1)
            else:
                session['candidate'], session['confirmations'] = label, 1
            cooled = session['last_gesture_at'] is None or now - session['last_gesture_at'] >= self.gesture_cooldown
            if session['confirmations'] >= self.gesture_frames and cooled:
                self._emit('gesture', session, now, label=label,
                           confidence=gesture.get('confidence', 0),
                           source=str(gesture.get('source', 'unknown'))[:128],hand_id=gesture.get('hand_id'),confidence_exact_frame_match=bool(gesture.get('confidence_exact_frame_match',False)))
                session['last_gesture_at'] = now
                session['confirmations'] = 0
        return self.snapshot(now)

    def reset(self, reason='reset', now=None):
        """Close all sessions; keep event/session IDs monotonic and retain history."""
        now = self._now(now)
        for key in list(self.sessions):
            self._leave(key, now, str(reason)[:128])
        return self.snapshot(now)

    def snapshot(self, now=None):
        # Reading never expires sessions: update([], now=...) drives timeout.
        now = self.last_now if now is None else float(now)
        now = 0 if now is None else now
        people = []
        for session in self.sessions.values():
            people.append({k: (list(v) if k == 'bbox' and v is not None else v)
                           for k, v in session.items()
                           if k not in ('candidate', 'confirmations', 'last_gesture_at')})
            people[-1].update(dwell_seconds=max(0, session['last_seen'] - session['entered_at']),
                              missing_seconds=max(0, now - session['last_seen']))
        return dict(schema_version=1, people=people, count=len(people),
                    latest_event_id=self.next_event - 1, capacity=self.max_sessions,config={'miss_timeout_seconds':self.miss_timeout,'gesture_confirm_frames':self.gesture_frames,'gesture_cooldown_seconds':self.gesture_cooldown,'gesture_min_confidence':self.gesture_min_confidence})

    def events_after(self, after=0):
        after = int(after)
        if after < 0:
            raise ValueError('after must be nonnegative')
        oldest = self.events[0]['id'] if self.events else self.next_event
        return dict(schema_version=1, events=[dict(e) for e in self.events if e['id'] > after],
                    oldest_event_id=oldest, latest_event_id=self.next_event - 1,
                    truncated=after < oldest - 1,
                    cursor_ahead=after > self.next_event - 1)
