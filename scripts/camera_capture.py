"""Bounded V4L2 reconnect loop. Does not restart the surrounding service."""
import time

def capture_frames(open_camera,stop,event,clock=time.monotonic):
    failures=0;reopens=0;healthy_since=None
    while not stop.is_set():
        cap=open_camera()
        try:
            if not cap.isOpened():raise RuntimeError('camera_open_failed')
            while not stop.is_set():
                ok,frame=cap.read()
                if not ok:
                    failures+=1;healthy_since=None
                    event('camera_read_failed')
                    if failures>=3:raise RuntimeError('camera_stream_lost')
                    stop.wait(.05);continue
                failures=0
                if healthy_since is None:healthy_since=clock()
                if clock()-healthy_since>=60:reopens=0
                yield frame,clock()
        except RuntimeError as exc:
            event(str(exc))
            reopens+=1
            if reopens>3:raise RuntimeError('camera_reconnect_limit') from exc
        finally:cap.release()
        if not stop.is_set():event('camera_reopening');stop.wait(min(4,reopens))
