"""Pose transport independent of appearance inference and teaching commits."""
import socket
import threading
import time
from collections import deque
from pose59 import PoseSender
from source import Source


class PoseStream(threading.Thread):
    def __init__(self,key,stop,url='http://127.0.0.1:8080',emit=False,hz=6.5):
        super().__init__(name='v46-pose59',daemon=True)
        if not 1<=hz<=8:raise ValueError('pose rate must be bounded')
        self.key,self.stop,self.url,self.emit,self.period=key,stop,url,emit,1/hz
        self.sender=PoseSender(key)
        self.frames=0;self.errors={};self.costs=deque(maxlen=1000)

    def run(self):
        sock=None
        try:
            source=Source(self.url)
            if self.emit:
                sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
                sock.bind(('',37869));sock.setblocking(False)
                self.sender.sock=sock
            while not self.stop.is_set():
                started=time.monotonic()
                try:
                    status,frame,_=source.sample()
                    if frame is not None:self.frames+=1
                    if sock and status.get('wireless',{}).get('esp_host'):
                        self.sender.target=(status['wireless']['esp_host'],37865)
                    self.sender.update(status,frame,emit=self.emit)
                except Exception as exc:
                    name=type(exc).__name__;self.errors[name]=self.errors.get(name,0)+1
                elapsed=time.monotonic()-started;self.costs.append(elapsed*1000)
                self.stop.wait(max(0,self.period-elapsed))
        except OSError as exc:
            self.errors['socket_unavailable']=str(exc)[:96]
        finally:
            if sock:sock.close()

    def report(self):
        costs=list(self.costs)
        return dict(self.sender.stats,wire_transmission_enabled=self.emit,source_frames=self.frames,
                    errors=dict(self.errors),loop_ms_mean=sum(costs)/len(costs) if costs else None,
                    target_hz=1/self.period)
