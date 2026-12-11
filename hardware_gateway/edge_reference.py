"""Host-only edge reference; no GPIO, network listener, or remote update agent."""
import json
import math
import os
from pathlib import Path
import tempfile

def finite(value):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value)>1e6:
        raise ValueError("invalid value")
    return float(value)

def validated(policy):
    if not isinstance(policy,dict) or set(policy)!={"version","threshold","below","above","safe"}:
        raise ValueError("invalid policy")
    if type(policy["version"]) is not int or not 1<=policy["version"]<=2**31-1:
        raise ValueError("invalid version")
    out={"version":policy["version"]}
    for field in ("threshold","below","above","safe"):
        out[field]=finite(policy[field])
    if any(not 0<=out[k]<=1 for k in ("below","above","safe")):
        raise ValueError("output outside reference limits")
    return out

class EdgeReference:
    """Locally approved rules only. Persist atomically; no physical actuation."""
    def __init__(self,path):
        self.path=Path(path)
        self.state={"active":None,"previous":None,"highest":0}
        self.connected=False
        if self.path.exists():
            if self.path.stat().st_size>4096:
                raise ValueError("state too large")
            s=json.loads(self.path.read_text())
            if set(s)!={"active","previous","highest"} or type(s["highest"]) is not int:
                raise ValueError("invalid state")
            for k in ("active","previous"):
                if s[k] is not None:
                    s[k]=validated(s[k])
                    if s[k]["version"]>s["highest"]: raise ValueError("invalid state version")
            self.state=s
    def _save(self,state):
        fd,temp=tempfile.mkstemp(dir=self.path.parent,prefix=".edge-")
        try:
            with os.fdopen(fd,"w") as f:
                json.dump(state,f,allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp,self.path)
            dfd=os.open(self.path.parent,os.O_DIRECTORY)
            try: os.fsync(dfd)
            finally: os.close(dfd)
        finally:
            if os.path.exists(temp): os.unlink(temp)
        self.state=state
    def install_local(self,policy):
        p=validated(policy)
        if p["version"]<=self.state["highest"]:
            raise ValueError("non-increasing policy version")
        self._save({"active":p,"previous":self.state["active"],"highest":p["version"]})
    def rollback_local(self):
        if self.state["previous"] is None:
            raise ValueError("no previous policy")
        self._save({"active":self.state["previous"],"previous":None,"highest":self.state["highest"]})
    def evaluate(self,value,*,fresh):
        p=self.state["active"]
        if p is None: return None
        if fresh is not True: return p["safe"]
        try: v=finite(value)
        except (ValueError,OverflowError): return p["safe"]
        return p["above"] if v>=p["threshold"] else p["below"]
    def status(self):
        p=self.state["active"]
        return {"connected":self.connected,"mode":"host_reference",
                "version":p["version"] if p else None,"highest":self.state["highest"]}
