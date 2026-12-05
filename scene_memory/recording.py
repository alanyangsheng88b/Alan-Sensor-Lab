"""Opt-in bounded raw MJPEG recording via existing loopback preview; no camera ownership."""
import hashlib
import json
import threading
import time


class Recorder:
    def __init__(self, root, fetch, max_bytes=100*1024*1024, hz=10):
        self.root,self.fetch,self.max_bytes,self.hz=root,fetch,max_bytes,hz
        self.stop=threading.Event();self.error=None;self.frames=0
        self.thread=threading.Thread(target=self.run,daemon=True)

    def run(self):
        total=0;digest=hashlib.sha256();intervals=[]
        try:
            with (self.root/'raw.mjpeg').open('xb') as video, (self.root/'video-index.jsonl').open('x') as index:
                while not self.stop.is_set():
                    mono=time.monotonic();begin=time.time()
                    jpeg=self.fetch('/raw.jpg',True)
                    if not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9'):
                        raise ValueError('invalid_jpeg')
                    if total+len(jpeg)>self.max_bytes:
                        raise RuntimeError('recording_capacity_reached')
                    video.write(jpeg);digest.update(jpeg)
                    row=dict(index=self.frames,offset=total,bytes=len(jpeg),
                             read_interval_unix=[begin,time.time()],exact_detector_frame_match=False)
                    index.write(json.dumps(row)+'\n');index.flush()
                    intervals.append([begin,time.time()]);total+=len(jpeg);self.frames+=1
                    self.stop.wait(max(0,1/self.hz-(time.monotonic()-mono)))
        except Exception as e:
            self.error=str(e)
        finally:
            gaps=[b[0]-a[0] for a,b in zip(intervals,intervals[1:])]
            summary=dict(frames=self.frames,bytes=total,sha256=digest.hexdigest(),error=self.error,
                         first_read_unix=intervals[0] if intervals else None,last_read_unix=intervals[-1] if intervals else None,
                         max_read_gap_s=max(gaps,default=None),requested_hz=self.hz,
                         meaning='time-indexed raw preview sampling; no sensor frame IDs; not guaranteed 30FPS sensor continuity')
            (self.root/'video-summary.json').write_text(json.dumps(summary,indent=2)+'\n')

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set();self.thread.join(timeout=5)
        if self.thread.is_alive():raise RuntimeError('recorder_shutdown_timeout')
