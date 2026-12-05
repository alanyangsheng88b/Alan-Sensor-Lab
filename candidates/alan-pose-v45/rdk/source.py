"""Read existing local HTTP metadata/image. Never opens another camera."""
import json
import math
import time
import urllib.request
from pathlib import Path
import sys

# Installed bundle includes the exact V3 adapter, not a second inference pipeline.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pose.engine import Engine, NAMES


class Source:
    def __init__(self, url='http://127.0.0.1:8080'):
        if url not in ('http://127.0.0.1:8080', 'http://127.0.0.1:8765'):
            raise ValueError('source must be existing loopback preview')
        self.url, self.engine = url, Engine()
        self.last = None
        self.instance = None

    def get(self, path, binary=False):
        with urllib.request.urlopen(self.url+path, timeout=.65) as response:
            data = response.read(4_000_001 if binary else 1_000_001)
        if len(data) > (4_000_000 if binary else 1_000_000):
            raise ValueError('source response too large')
        return data if binary else json.loads(data)

    def sample(self):
        status, meta = self.get('/status'), self.get('/interaction')
        stamp = meta.get('updated_at', 0)
        if (status.get('model') != 'tros-body' or meta.get('stale') or not meta.get('active')
                or not isinstance(stamp, (int, float)) or not math.isfinite(stamp)
                or not 0 <= time.time()-stamp <= .6):
            raise ValueError('fresh TROS source required')
        instance = meta.get('server_instance')
        if instance != self.instance:
            self.engine = Engine()
            self.last = None
            self.instance = instance
        source_id=meta.get('source_frame')
        fid=(source_id,meta.get('source_revision',0)) if source_id is not None else None
        if fid is None or fid == self.last:
            return status, None, meta
        self.last = fid
        native = self.engine.update(meta.get('persons', []), meta.get('hands', []),
                                    640, 480, meta.get('count', 0), time.monotonic())
        people = []
        for p in native['people']:
            record = {'track_id': p['track_id'], 'body': p['points']}
            for side in ('left_hand', 'right_hand'):
                hand = p.get(side)
                # Preserve unknown confidence and the original geometric validity
                # separately. Out-of-frame points are data, not known zero scores.
                record[side] = [[x, y, confidence, bool(valid)] for x, y, confidence, valid in hand['points']] if hand else []
            people.append(record)
        frame = {'timestamp': stamp, 'people': people, 'model_version': 'tros-body-native59-v3',
                 'source_frame': fid, 'raw_hands': meta.get('hands', []),
                 'baseline_label': NAMES.get(native['main'], '识别中'), 'baseline_valid': native['valid'],
                 'hand_diagnostics': native.get('hand_diagnostics', []),
                 'hand_counts': {'raw':len(meta.get('hands', [])), 'associated':len(native['hands']),
                                 'left':sum(h['side']==0 for h in native['hands']),
                                 'right':sum(h['side']==1 for h in native['hands'])},
                 'unassociated_hands': len(meta.get('hands', []))-len(native['hands'])}
        return status, frame, meta

    def crops(self, meta):
        """Unsynchronised HTTP baseline: reject >250ms span; no raw frame persisted."""
        import cv2
        import numpy as np
        start = time.time()
        if not 0 <= start-meta.get('updated_at', 0) <= .25:
            return {}
        data = self.get('/raw.jpg', binary=True)
        if time.time()-meta['updated_at'] > .25:
            return {}
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError('image decode failed')
        height, width = image.shape[:2]
        if (width, height) != (640, 480):
            raise ValueError('coordinate/image dimension mismatch')
        result = {}
        for p in meta.get('persons', [])[:128]:
            box = p.get('bbox')
            if not isinstance(box, (list, tuple)) or len(box) != 4 or not all(math.isfinite(v) for v in box):
                continue
            x1, y1, x2, y2 = box
            x1, x2 = max(0, int(x1)), min(width, int(x2))
            y1, y2 = max(0, int(y1)), min(height, int(y2))
            if x2-x1 >= 24 and y2-y1 >= 48:
                result[int(p['track_id'])] = image[y1:y2, x1:x2].copy()
        return result
