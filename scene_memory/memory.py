"""Bounded, in-memory metadata history; no images, network access or action inference.

Call add() only with externally verified current detector counts. Source identity is
(model, session); a session must change whenever the detector restarts. Count deltas
are observations, not proof of individual people entering or leaving.
"""
from collections import deque
import math
import threading
import time


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


class SceneMemory:
    def __init__(self, window_s=10, max_samples=300, max_events=100,
                 max_gap_s=2.5, clock=time.monotonic):
        if (not _finite(window_s) or not 0 < window_s <= 10
                or type(max_samples) is not int or not 2 <= max_samples <= 10000
                or type(max_events) is not int or not 1 <= max_events <= 10000
                or not _finite(max_gap_s) or not 0 < max_gap_s <= window_s):
            raise ValueError('invalid memory bounds')
        self.window_s, self.max_gap_s = window_s, max_gap_s
        self.samples = deque(maxlen=max_samples)
        self.events = deque(maxlen=max_events)
        self.clock = clock
        self._last_now = None
        self._source = None
        self._fault = None
        self._last_frame = None
        self._lock = threading.Lock()
        self._generation = 0
        self._reset_reason = 'initial'
        self._sample_overflow = False
        self._event_overflow = False
        self._gap_until = None

    def _reset(self, reason):
        self.samples.clear(); self.events.clear()
        self._last_frame = None
        self._generation += 1
        self._reset_reason = reason
        self._sample_overflow = self._event_overflow = False
        self._gap_until = None

    def _now(self):
        now = self.clock()
        if not _finite(now):
            self._reset('invalid_clock')
            self._fault = 'invalid_monotonic_clock'
            raise ValueError('invalid monotonic clock')
        if self._last_now is not None and now < self._last_now:
            self._reset('clock_rollback')
            self._fault = 'monotonic_clock_rollback'
            self._last_now = now
            raise ValueError('monotonic clock moved backwards')
        self._last_now = now
        cutoff = now-self.window_s
        while self.samples and self.samples[0]['monotonic'] < cutoff:
            self.samples.popleft()
        while self.events and self.events[0]['monotonic'] < cutoff:
            self.events.popleft()
        return now

    def add(self, count, frame_id, model, session):
        """Accept one externally validated sample; duplicate/frozen frames are rejected.

        Returns the new sample dictionary. Count changes after a sampling gap are
        deliberately not interpreted as events. No caller timestamp can forge age.
        """
        if type(count) is not int or not 0 <= count <= 9999:
            raise ValueError('count must be an externally verified integer 0..9999')
        if type(frame_id) is not int or not 0 <= frame_id <= 2**63-1:
            raise ValueError('frame_id must be an integer')
        if any(not isinstance(x, str) or not x.strip() or len(x) > 200 for x in (model, session)):
            raise ValueError('model and detector session are required')
        with self._lock:
            now = self._now()
            source = model, session
            if source != self._source:
                self._reset('source_changed' if self._source is not None else 'initial_source')
                self._source = source
                self._fault = None
            if self._last_frame is not None and frame_id <= self._last_frame:
                self._fault = 'duplicate_or_frozen_source_frame'
                raise ValueError('source frame did not advance; new session required after restart')
            previous = self.samples[-1] if self.samples else None
            gap = (previous is None or now-previous['monotonic'] > self.max_gap_s
                   or self._fault is not None)
            if gap and previous is not None:
                self._gap_until = now+self.window_s
            if previous and not gap and previous['count'] != count:
                if len(self.events) == self.events.maxlen:
                    self._event_overflow = True
                self.events.append({'monotonic': now, 'from_count': previous['count'],
                                    'to_count': count, 'delta': count-previous['count'],
                                    'from_monotonic': previous['monotonic'],
                                    'from_frame': previous['frame_id'], 'to_frame': frame_id,
                                    'meaning': 'observed_count_change_not_individual_entry_exit'})
            sample = {'monotonic': now, 'count': count, 'frame_id': frame_id,
                      'model': model, 'session': session}
            if len(self.samples) == self.samples.maxlen:
                self._sample_overflow = True
            self.samples.append(sample)
            self._last_frame, self._fault = frame_id, None
            return dict(sample)

    def observe(self, count, frame_id, model, session, sampled_unix=None):
        """Alias for add; optional wall timestamp is validated, never used for aging."""
        if sampled_unix is not None and (not _finite(sampled_unix) or sampled_unix <= 0):
            raise ValueError('invalid source wall timestamp')
        return self.add(count, frame_id, model, session)

    def mark_fault(self, reason='source_unavailable'):
        """Record source unavailability without inventing a zero-person sample."""
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 200:
            raise ValueError('fault reason must be a short nonempty string')
        with self._lock:
            self._now()
            self._fault = reason

    def snapshot(self):
        """Return observed window statistics, freshness and explicit coverage limits."""
        with self._lock:
            now = self._now()
            rows = list(self.samples)
            age = now-rows[-1]['monotonic'] if rows else None
            fresh = bool(rows and age <= self.max_gap_s and self._fault is None)
            gaps = any(b['monotonic']-a['monotonic'] > self.max_gap_s for a,b in zip(rows, rows[1:]))
            known_gap = bool(gaps or (self._gap_until is not None and now < self._gap_until))
            coverage = rows[-1]['monotonic']-rows[0]['monotonic'] if rows else 0
            counts = [s['count'] for s in rows]
            return {'window_s': self.window_s, 'sample_count': len(rows),
                    'source': {'model': self._source[0], 'session': self._source[1]} if self._source else None,
                    'generation': self._generation, 'reset_reason': self._reset_reason,
                    'status': 'live' if fresh else 'unavailable',
                    'fault': self._fault or (None if fresh else 'missing_or_stale_samples'),
                    'last_sample_age_s': age, 'observed_span_s': coverage,
                    'full_window_observed': bool(fresh and coverage >= self.window_s
                                                 and not known_gap and not self._sample_overflow),
                    'window_coverage_with_sampling_tolerance': bool(fresh and coverage >= self.window_s-self.max_gap_s
                                                                  and not known_gap and not self._sample_overflow),
                    'sampling_gaps': known_gap, 'sample_capacity_truncated': self._sample_overflow,
                    'event_capacity_truncated': self._event_overflow,
                    'current_count': counts[-1] if fresh else None,
                    'observed_counts': {'start': counts[0], 'end': counts[-1],
                                        'min': min(counts), 'max': max(counts)} if counts else None,
                    'events': [dict(e, from_before_window=e['from_monotonic'] < now-self.window_s)
                               for e in self.events],
                    'meaning': '仅为已验证人数采样的短时记录；人数变化不证明独立人员进出，不推断动作'}


Memory = SceneMemory
