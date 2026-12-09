"""Root-local, fixed-file Gateway deployment helper. No network listener, sudo rule or shell."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import stat
import subprocess
import tempfile
import time
import urllib.request

APP=Path("/opt/alan-gateway")
FILES=("gateway.py","bus.py","diagnostics.py","index.html")
SERVICES=("alan-gateway.service","alan-mqtt.service")
ID=re.compile(r"[0-9a-f]{64}\Z")
LIMIT=1024*1024

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def canonical(obj):
    return (json.dumps(obj,sort_keys=True,separators=(",",":"))+"\n").encode()

def syncdir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)

def atomic(path,raw):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".state-")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(raw); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path); syncdir(path.parent)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

class Store:
    def __init__(self,base=APP,owner=0):
        self.base=Path(base); self.owner=owner
        self.releases=self.base/"releases"; self.link=self.base/"current"
        self.statefile=self.base/"deploy-state.json"
        self.secure(self.base,True)
        self.releases.mkdir(mode=0o755,exist_ok=True)
        self.secure(self.releases,True)
        self.releases.chmod(0o755)
    def secure(self,p,directory=False):
        st=p.lstat()
        if st.st_uid!=self.owner or st.st_mode & 0o022 or (not stat.S_ISDIR(st.st_mode) if directory else not stat.S_ISREG(st.st_mode)):
            raise ValueError("untrusted file or directory")
        return st
    def read(self,p):
        st=self.secure(p)
        if not 0<st.st_size<=LIMIT: raise ValueError("invalid file size")
        raw=p.read_bytes()
        if len(raw)!=st.st_size: raise ValueError("file changed")
        return raw
    def verify(self,release):
        if not isinstance(release,str) or not ID.fullmatch(release): raise ValueError("invalid release ID")
        folder=self.releases/release; self.secure(folder,True)
        raw=self.read(folder/"manifest.json")
        if digest(raw)!=release: raise ValueError("manifest digest mismatch")
        m=json.loads(raw)
        if set(m)!={"application","files"} or m["application"]!="alan-gateway-code" or set(m["files"])!=set(FILES):
            raise ValueError("invalid manifest")
        for name in FILES:
            if digest(self.read(folder/name))!=m["files"][name]: raise ValueError("payload digest mismatch")
        return release
    def stage(self,source):
        # Local root approval only: caller must review and own the source directory.
        source=Path(source); self.secure(source,True)
        raw={name:self.read(source/name) for name in FILES}
        manifest=canonical({"application":"alan-gateway-code","files":{n:digest(v) for n,v in raw.items()}})
        release=digest(manifest); target=self.releases/release
        if target.exists(): return self.verify(release)
        if len(list(self.releases.iterdir()))>=32: raise ValueError("release cache full")
        with tempfile.TemporaryDirectory(dir=self.releases,prefix=".stage-") as temp:
            folder=Path(temp)/"code"; folder.mkdir(mode=0o755); folder.chmod(0o755)
            for name,data in dict(raw,**{"manifest.json":manifest}).items():
                p=folder/name
                with p.open("wb") as f: f.write(data); f.flush(); os.fsync(f.fileno())
                p.chmod(0o644)
            syncdir(folder); os.replace(folder,target); syncdir(self.releases)
        return self.verify(release)
    def current(self):
        target=os.readlink(self.link)
        if not target.startswith("releases/") or not ID.fullmatch(target[9:]): raise ValueError("invalid current link")
        return self.verify(target[9:])
    def point(self,release):
        self.verify(release)
        with tempfile.TemporaryDirectory(dir=self.base,prefix=".link-") as temp:
            tmp=Path(temp)/"current"; tmp.symlink_to("releases/"+release)
            os.replace(tmp,self.link); syncdir(self.base)
    def state(self):
        obj=json.loads(self.read(self.statefile))
        if set(obj)!={"active","previous","pending"}: raise ValueError("bad state")
        self.verify(obj["active"])
        if obj["previous"] is not None and not ID.fullmatch(obj["previous"]): raise ValueError("invalid previous release ID")
        if obj["pending"] is not None:
            p=obj["pending"]
            if set(p)!={"old","candidate"} or p["old"]!=obj["active"]: raise ValueError("bad transaction")
            if not ID.fullmatch(p["candidate"]): raise ValueError("invalid candidate ID")
        return obj
    def save(self,obj):
        atomic(self.statefile,canonical(obj))
    def initialize(self,source):
        if self.link.is_symlink() or self.link.exists() or self.statefile.exists(): raise ValueError("already initialized")
        release=self.stage(source); self.point(release)
        self.save({"active":release,"previous":None,"pending":None})
        return release
    def recover(self):
        obj=self.state()
        if obj["pending"] is not None:
            self.point(obj["pending"]["old"]); obj["pending"]=None; self.save(obj)
        if self.current()!=obj["active"]: raise ValueError("unexpected current version")
        return obj
    def activate(self,release,restart,health):
        obj=self.recover(); old=obj["active"]
        self.verify(release)
        if release==old: raise ValueError("already active")
        obj["pending"]={"old":old,"candidate":release}; self.save(obj)
        try:
            self.point(release); restart(); health()
        except Exception:
            # Keep pending until known-good fallback is healthy.
            self.point(old); restart(); health()
            obj["pending"]=None; self.save(obj)
            raise ValueError("candidate failed; restored previous release") from None
        self.save({"active":release,"previous":old,"pending":None})
        return release

def systemctl(action,service,check=True):
    if action not in ("start","stop","restart","is-active") or service not in (*SERVICES,"alan-gateway-recover.service"):
        raise ValueError("service operation not allowed")
    return subprocess.run(["/usr/bin/systemctl",action,"--quiet",service],stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30,check=check).returncode==0

def health():
    cfg=json.loads(Path("/etc/alan-gateway/config.json").read_text())
    ip=cfg["web_bind"]
    import ipaddress
    addr=ipaddress.IPv4Address(ip)
    if not any(addr in ipaddress.IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16")):
        raise ValueError("unexpected bind address")
    context=ssl.create_default_context(cafile="/etc/alan-gateway/alan-ca.crt")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=context))
    for _ in range(12):
        try:
            if all(systemctl("is-active",s,False) for s in SERVICES):
                with opener.open("https://"+ip+":8780/",timeout=2) as r:
                    if r.status==200 and b"Alan Hardware Gateway" in r.read(65536): return
        except OSError: pass
        time.sleep(1)
    raise ValueError("gateway health check failed")

def main():
    if os.geteuid()!=0: raise SystemExit("local root approval required")
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=("initialize","stage","activate","rollback","recover","status","start","stop","restart"))
    p.add_argument("argument",nargs="?")
    a=p.parse_args()
    if (a.action in ("initialize","stage","activate","start","stop","restart")) != (a.argument is not None):
        p.error("wrong argument count")
    store=Store()
    with (APP/"admin.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if a.action in ("initialize","stage"):
            print(getattr(store,a.action)(a.argument))
        elif a.action=="recover": store.recover()
        elif a.action=="status":
            print(json.dumps(dict(store.state(),services={s:systemctl("is-active",s,False) for s in SERVICES})))
        elif a.action in ("activate","rollback"):
            if not systemctl("is-active","alan-gateway-recover.service",False): raise ValueError("recovery unit inactive")
            state=store.recover()
            target=a.argument if a.action=="activate" else state["previous"]
            if target is None: raise ValueError("no previous version")
            print(store.activate(target,lambda:systemctl("restart","alan-gateway.service"),health))
        else:
            if a.argument not in SERVICES: raise ValueError("service not allowed")
            systemctl(a.action,a.argument)

if __name__=="__main__":
    try: main()
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        # Do not echo paths, credentials or arbitrary process output.
        raise SystemExit("local admin operation failed: "+type(exc).__name__) from None
