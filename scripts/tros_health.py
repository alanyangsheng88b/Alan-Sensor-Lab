"""Small scheduling and bounded recovery primitives, independent of ROS/OpenCV."""
import time

def spin_cycle(spin, flush, deadline, running=lambda:True, clock=time.monotonic):
    # Frame acquisition/encoding can consume the entire frame period. ROS must
    # still receive a callback or pending body/hand results can never be drained.
    count=0
    while running() and (count==0 or clock()<deadline):
        spin(max(0.,min(.005,deadline-clock())))
        flush()
        count+=1
        if count>=64:break
    return count

class Recovery:
    def __init__(self):
        self.failures=0;self.restarts=0;self.next_retry=0.;self.last_reason=None
    def failed(self,reason,now):
        self.failures+=1;self.last_reason=str(reason)[:160]
        return self.failures>=3
    def healthy(self):self.failures=0
    def retry(self,now):
        if now<self.next_retry or self.restarts>=3:return False
        self.restarts+=1;self.next_retry=now+min(300,30*2**(self.restarts-1));return True

class Inflight:
    """Bound published work independently of retained rendering images."""
    def __init__(self,limit=3,expiry=2.):
        self.limit=limit;self.expiry=expiry;self.pending={};self.expired=0
    def room(self,now):
        for key,t in list(self.pending.items()):
            if now-t>self.expiry:self.pending.pop(key);self.expired+=1
        return len(self.pending)<self.limit
    def publish(self,key,now):
        if not self.room(now):raise ValueError('inference queue full')
        self.pending[key]=now
    def completed(self,key):self.pending.pop(key,None)

class ResultOrder:
    """Upgrade only the current source frame; never rewind the body stream."""
    def __init__(self):self.latest=-1;self.kind=None;self.revision=0;self.late_drops=0
    def accept(self,key,kind):
        seq=int(key)
        if seq<self.latest:self.late_drops+=1;return False
        if seq==self.latest:
            if self.kind!='body_fallback' or kind!='gesture':return False
            self.kind=kind;self.revision+=1;return True
        self.latest=seq;self.kind=kind;self.revision=0;return True
