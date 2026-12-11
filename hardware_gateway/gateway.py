"""RDK gateway: independent of camera/SSH; all bus state belongs to the asyncio loop."""
import asyncio
import json
import math
import ipaddress
import fcntl
import socket
import struct
from urllib.parse import urlsplit
import logging
import os
from pathlib import Path
import secrets
import hashlib
import sqlite3
import re
from collections import deque
import ssl
import time

from aiohttp import web, ClientSession, ClientTimeout, WSMsgType
import paho.mqtt.client as mqtt
from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import AsyncIOOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient
from bus import Bus, name
from diagnostics import snapshot as host_snapshot

LOG = logging.getLogger("alan-gateway")
BASE = Path(__file__).resolve().parent
PREFIX = "alan/v1/device/"


def vision_projection(status, meta, now=None):
    """Bounded, authenticated projection of the existing loopback vision service.
    No images, names, identity profiles, raw payloads, or user-controlled URLs.
    Coordinates follow the existing 640x480 TROS capture pipeline.
    """
    now=time.time() if now is None else now
    def num(v,lo,hi):
        return v if type(v) in (int,float) and math.isfinite(v) and lo<=v<=hi else None
    model=status.get("model")
    if model not in ("tros-body","yolov5","yolov8","yolov10","yolov8-seg"):
        model="unknown"
    stamp=num(meta.get("updated_at"),0,now)
    frame_age=num(status.get("frame_age_s"),0,86400)
    capture_age=num(status.get("capture_age_s"),0,86400)
    fresh=model=="tros-body" and meta.get("active") is True and not meta.get("stale") and stamp is not None and now-stamp<=1
    result={"sampled_at":now,"model":model,"state":"live" if fresh else "other_model" if model not in ("tros-body","unknown") else "stale",
            "fps":num(status.get("fps"),0,1000),"bpu_ms":num(status.get("bpu_ms"),0,60000),
            "processing_ms":num(status.get("processing_ms"),0,60000),"capture_age_s":capture_age,"frame_age_s":frame_age,
            "capture_id":num(status.get("capture_id"),0,1e12),"source_frame":num(meta.get("source_frame"),0,1e12) if fresh else None,
            "count":num(meta.get("count"),0,128) if fresh else None,"people":[],"hands":[],"width":640,"height":480}
    if not fresh:
        return result
    def points(item,limit):
        xy=item.get("keypoints")
        scores=item.get("keypoint_confidence")
        if not isinstance(xy,list): return []
        if not isinstance(scores,list): scores=[]
        out=[]
        for i,p in enumerate(xy[:limit]):
            if not isinstance(p,(list,tuple)) or len(p)<2:
                out.append(None); continue
            x,y=num(p[0],0,639.999),num(p[1],0,479.999)
            c=num(scores[i],0,1) if i<len(scores) else None
            out.append([round(x,2),round(y,2),c] if x is not None and y is not None and (c is None or c>=.35) else None)
        return out
    for key,limit,cap in (("persons",17,8),("hands",21,16)):
        items=meta.get(key)
        if not isinstance(items,list): continue
        dest="people" if key=="persons" else "hands"
        for item in items[:cap]:
            if not isinstance(item,dict): continue
            pts=points(item,limit)
            if any(p is not None for p in pts):
                result[dest].append({"points":pts})
    return result

def lan_bind(value):
    addr=ipaddress.IPv4Address(value)
    networks=("127.0.0.0/8","10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","169.254.0.0/16")
    if not any(addr in ipaddress.IPv4Network(n) for n in networks):
        raise ValueError("web_bind must be a specific private or loopback IPv4")
    return str(addr)

def web_interfaces(cfg):
    value=cfg.get("web_interfaces",[])
    if not isinstance(value,list) or len(value)>2 or any(x not in ("wlan0","ap0") for x in value) or len(set(value))!=len(value):
        raise ValueError("web_interfaces must contain only wlan0/ap0")
    return value

def interface_ipv4(interface):
    # Read-only Linux ioctl; no privileged helper or network configuration writes.
    if interface not in ("wlan0","ap0"):
        raise ValueError("interface not allowed")
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            raw=fcntl.ioctl(s.fileno(),0x8915,struct.pack("256s",interface.encode()))
        return socket.inet_ntoa(raw[20:24])
    except OSError:
        return None

def desired_web_addresses(cfg,lookup=interface_ipv4):
    interfaces=web_interfaces(cfg)
    if not interfaces:
        return {lan_bind(cfg.get("web_bind","127.0.0.1"))}
    addresses=set()
    for interface in interfaces:
        value=lookup(interface)
        if value:
            try:
                ip=lan_bind(value)
                if not ipaddress.IPv4Address(ip).is_loopback: addresses.add(ip)
            except ValueError:
                continue
    return addresses

async def refresh_web_sites(runner,tls,cfg,sites,lookup=interface_ipv4):
    desired=desired_web_addresses(cfg,lookup)
    for ip in sorted(desired-set(sites)):
        site=web.TCPSite(runner,ip,8780,ssl_context=tls)
        try:
            await site.start()
        except OSError:
            # aiohttp may register the site before binding; unregister on failure.
            try: await site.stop()
            except Exception: pass
            LOG.warning("Web listener unavailable on selected interface")
            continue
        sites[ip]=site
    for ip in set(sites)-desired:
        await sites.pop(ip).stop()

async def follow_web_interfaces(runner,tls,cfg,sites):
    while True:
        await asyncio.sleep(2)
        await refresh_web_sites(runner,tls,cfg,sites)

def origin_allowed(origin,host,approved):
    if origin == "https://"+host:
        return True
    if not isinstance(origin,str) or not isinstance(approved,list) or len(approved)>8 or origin not in approved:
        return False
    try:
        u=urlsplit(origin)
        return (len(origin)<=256 and u.scheme=="https" and bool(u.hostname) and
                u.username is None and u.password is None and not u.path and
                not u.query and not u.fragment and "*" not in origin and
                (u.port is None or 1<=u.port<=65535))
    except ValueError:
        return False

COOKIE="__Host-alan_session"
LONG_SESSION_TTL=365*86400
SESSION_TTLS={"session":8*3600,"week":7*86400,"long":LONG_SESSION_TTL}
def secret_digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def valid_admin_verifier(value):
    return isinstance(value,str) and bool(re.fullmatch(r"(?:[a-f0-9]{64}|scrypt\$[a-f0-9]{32}\$[a-f0-9]{64})",value))

def password_verifier(password):
    salt=secrets.token_bytes(16)
    derived=hashlib.scrypt(password.encode("utf-8"),salt=salt,n=16384,r=8,p=1,dklen=32)
    return "scrypt$"+salt.hex()+"$"+derived.hex()

def verify_admin_password(password,verifier):
    if not isinstance(password,str) or len(password)>128 or not valid_admin_verifier(verifier):
        return False
    if verifier.startswith("scrypt$"):
        _,salt,expected=verifier.split("$")
        actual=hashlib.scrypt(password.encode("utf-8"),salt=bytes.fromhex(salt),n=16384,r=8,p=1,dklen=32)
        return secrets.compare_digest(actual,bytes.fromhex(expected))
    return secrets.compare_digest(secret_digest(password),verifier)

def acceptable_new_password(password):
    return (isinstance(password,str) and 12<=len(password)<=128 and password==password.strip()
            and len(set(password))>=5 and not password.isdecimal())

class BrowserAuth:
    """Local bounded session store. Only hashes of bearer secrets are stored."""
    def __init__(self,admin_hash="",db_path=None):
        self.admin_anchor=admin_hash if valid_admin_verifier(admin_hash) else ""
        self.admin_hash=self.admin_anchor
        self.db=sqlite3.connect(db_path or ":memory:")
        self.db.execute("CREATE TABLE IF NOT EXISTS sessions (sid TEXT PRIMARY KEY, expires REAL NOT NULL)")
        # Separate table preserves V2.2's two-column sessions schema on rollback.
        self.db.execute("CREATE TABLE IF NOT EXISTS session_admins (sid TEXT PRIMARY KEY, key_id TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS long_sessions (sid TEXT PRIMARY KEY)")
        self.db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value INTEGER NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS admin_password (anchor TEXT PRIMARY KEY, verifier TEXT NOT NULL)")
        if self.admin_anchor:
            row=self.db.execute("SELECT verifier FROM admin_password WHERE anchor=?",(secret_digest(self.admin_anchor),)).fetchone()
            if row:
                if not valid_admin_verifier(row[0]): raise ValueError("invalid stored admin verifier")
                self.admin_hash=row[0]
        self.db.commit()
        self.elevated={}
        self.pair=None
        self.attempts=deque()
        self.persistent=db_path is not None
    def limited(self):
        now=time.monotonic()
        while self.attempts and self.attempts[0]<now-60: self.attempts.popleft()
        if len(self.attempts)>=30: return True
        self.attempts.append(now)
        return False
    def prune(self):
        self.db.execute("DELETE FROM sessions WHERE expires<=?",(time.time(),))
        self.db.execute("DELETE FROM session_admins WHERE sid NOT IN (SELECT sid FROM sessions)")
        self.db.execute("DELETE FROM long_sessions WHERE sid NOT IN (SELECT sid FROM sessions)")
        self.db.commit()
        now=time.monotonic()
        self.elevated={k:v for k,v in self.elevated.items() if v>now}
    def session(self,raw):
        if not isinstance(raw,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",raw): return None
        sid=secret_digest(raw)
        row=self.db.execute("SELECT expires FROM sessions WHERE sid=?",(sid,)).fetchone()
        return sid if row and row[0]>time.time() else None
    def issue(self,remember,old=None,role="operator"):
        if role not in ("operator","admin"): raise ValueError("invalid session role")
        mode=("week" if remember else "session") if type(remember) is bool else remember
        if not isinstance(mode,str) or mode not in SESSION_TTLS: raise ValueError("invalid session duration")
        if mode=="long" and not self.persistent: raise ValueError("long session requires persistent storage")
        self.prune()
        if old: self.revoke(old)
        if self.db.execute("SELECT count(*) FROM sessions").fetchone()[0]>=64:
            raise web.HTTPServiceUnavailable()
        raw=secrets.token_urlsafe(32)
        ttl=SESSION_TTLS[mode]
        sid=secret_digest(raw)
        self.db.execute("INSERT INTO sessions VALUES (?,?)",(sid,time.time()+ttl))
        if mode=="long": self.db.execute("INSERT INTO long_sessions VALUES (?)",(sid,))
        if role=="admin" and self.admin_hash:
            self.db.execute("INSERT INTO session_admins VALUES (?,?)",(sid,secret_digest(self.admin_hash)))
        self.db.commit()
        return raw,ttl
    def renew_long(self,sid):
        # Refresh at most daily. The database never extends an expired or revoked session.
        now=time.time()
        row=self.db.execute("SELECT expires FROM sessions JOIN long_sessions USING(sid) WHERE sid=?",(sid,)).fetchone()
        if not row or row[0]<=now or row[0]>now+LONG_SESSION_TTL-86400: return False
        with self.db: self.db.execute("UPDATE sessions SET expires=? WHERE sid=?",(now+LONG_SESSION_TTL,sid))
        return True
    def revoke(self,sid):
        if sid:
            self.db.execute("DELETE FROM sessions WHERE sid=?",(sid,))
            self.db.execute("DELETE FROM session_admins WHERE sid=?",(sid,))
            self.db.execute("DELETE FROM long_sessions WHERE sid=?",(sid,))
            self.db.commit()
            self.elevated.pop(sid,None)
    def revoke_others(self,sid):
        self.db.execute("DELETE FROM sessions WHERE sid!=?",(sid,))
        self.db.execute("DELETE FROM session_admins WHERE sid!=?",(sid,))
        self.db.execute("DELETE FROM long_sessions WHERE sid!=?",(sid,))
        self.db.commit()
        self.elevated={k:v for k,v in self.elevated.items() if k==sid}
        self.pair=None
    def is_admin(self,sid):
        if not sid: return False
        row=self.db.execute("SELECT expires FROM sessions WHERE sid=?",(sid,)).fetchone()
        if not row or row[0]<=time.time(): return False
        direct=self.db.execute("SELECT key_id FROM session_admins WHERE sid=?",(sid,)).fetchone()
        return bool((direct and self.admin_hash and secrets.compare_digest(direct[0],secret_digest(self.admin_hash))) or self.elevated.get(sid,0)>time.monotonic())
    def check_admin_secret(self,secret):
        return verify_admin_password(secret,self.admin_hash)
    def change_password(self,sid,current,new):
        if not self.persistent or not self.admin_anchor or not self.is_admin(sid):
            return False
        if not acceptable_new_password(new) or not self.check_admin_secret(current) or self.check_admin_secret(new):
            return False
        verifier=password_verifier(new)
        with self.db:
            self.db.execute("DELETE FROM admin_password")
            self.db.execute("INSERT INTO admin_password VALUES (?,?)",(secret_digest(self.admin_anchor),verifier))
            self.db.execute("DELETE FROM sessions")
            self.db.execute("DELETE FROM session_admins")
            self.db.execute("DELETE FROM long_sessions")
        self.admin_hash=verifier
        self.elevated.clear()
        self.pair=None
        return True
    def lock(self,sid):
        self.elevated.pop(sid,None)
        self.db.execute("DELETE FROM session_admins WHERE sid=?",(sid,))
        self.db.commit()
    def elevate(self,sid,secret):
        if not sid or not self.check_admin_secret(secret):
            return False
        self.prune()
        self.elevated[sid]=time.monotonic()+300
        return True
    def new_pair(self):
        code=f"{secrets.randbelow(100_000_000):08d}"
        self.pair=[secret_digest(code),time.monotonic()+180,5]
        return code
    def redeem(self,code):
        p=self.pair
        if not p or p[1]<=time.monotonic() or p[2]<=0:
            self.pair=None
            return False
        p[2]-=1
        if isinstance(code,str) and re.fullmatch(r"[0-9]{8}",code) and secrets.compare_digest(secret_digest(code),p[0]):
            self.pair=None
            return True
        if p[2]<=0: self.pair=None
        return False
    def guest_enabled(self):
        row=self.db.execute("SELECT value FROM settings WHERE key='guest_enabled'").fetchone()
        return bool(row[0]) if row else True
    def set_guest(self,value):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES ('guest_enabled',?)",(int(value),))
        self.db.commit()

def browser_auth():
    # Optional systemd StateDirectory; existing installs without it remain memory-only.
    state=os.environ.get("STATE_DIRECTORY")
    db_path=None
    if state:
        if state!="/var/lib/alan-gateway-auth": raise ValueError("unexpected auth state directory")
        db_path=str(Path(state)/"sessions.sqlite3")
    key=Path("/etc/alan-gateway/admin-token.sha256")
    admin_hash=key.read_text().strip() if key.exists() else ""
    return BrowserAuth(admin_hash,db_path)

class Gateway:
    def __init__(self, cfg):
        self.cfg = cfg
        self.bus = Bus(cfg)
        self.mqtt = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id="alan-gateway")
        self.mqtt.username_pw_set("gateway",cfg["mqtt_password"])
        self.mqtt.reconnect_delay_set(1,30)
        self.mqtt.max_queued_messages_set(64)
        self.mqtt.on_connect = self.on_connect
        self.mqtt.on_message = self.on_message
        self.osc_out = [SimpleUDPClient(x["host"],x["port"]) for x in cfg.get("osc_targets",[])]
        self.source_ok = False
        self.vision = {"state":"unavailable"}
        self.preview_busy = False
        self.preview_last = -100.0
        self.loop = None
        self.peers = 0
        self.token = cfg["web_token"]
        if len(self.token) < 32:
            raise ValueError("web token too short")
        self.last_login = []
        self.host = {}
        self.auth = browser_auth()

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if not reason_code.is_failure:
            client.subscribe([(PREFIX+"+/telemetry/+",0),(PREFIX+"+/ack/+",1)])

    def on_message(self, client, userdata, message):
        if len(message.payload) <= 4096 and self.loop is not None:
            self.loop.call_soon_threadsafe(self.accept_mqtt,message.topic,bytes(message.payload),message.retain)

    def accept_mqtt(self, topic, raw, retained):
        try:
            parts = topic.split("/")
            if len(parts)!=6 or not topic.startswith(PREFIX):
                return
            device,kind,signal = parts[3:]
            name(device); name(signal)
            if device.startswith("rdk-") or device.startswith("osc-"):
                return
            data = json.loads(raw)
            if kind == "telemetry":
                self.ingest(device,signal,data["value"],"mqtt",retained=retained)
            elif kind == "ack" and not retained:
                self.bus.ack(device,signal,data)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            return

    def send_command(self, device, signal, payload):
        if not self.mqtt.is_connected():
            raise ValueError("MQTT broker disconnected")
        result = self.mqtt.publish(PREFIX+device+"/command/"+signal,json.dumps(payload),qos=1,retain=False)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise ValueError("MQTT publish failed")
        return {"status":"queued","request_id":payload["request_id"]}

    def ingest(self, device, signal, value, transport, *, retained=False):
        item = self.bus.ingest(device,signal,value,transport,retained=retained)
        if retained:
            return
        for target in self.osc_out:
            try:
                target.send_message("/alan/out/"+device+"/"+signal,float(item["value"]))
            except OSError:
                pass
        if self.mqtt.is_connected():
            if transport != "mqtt":
                self.mqtt.publish("alan/v1/signal/"+device+"/"+signal,json.dumps(item),qos=0,retain=False)
            for d,s,payload in self.bus.mapped(item):
                try:
                    self.send_command(d,s,payload)
                except ValueError:
                    pass

    def osc_input(self, peer, address, *args):
        if peer[0] not in self.cfg.get("osc_allowed_ips",["127.0.0.1"]):
            return
        try:
            parts = address.split("/")
            if len(parts)!=5 or parts[1:3]!=["alan","in"] or len(args)!=1:
                return
            self.ingest("osc-"+name(parts[3]),name(parts[4]),args[0],"osc")
        except (ValueError,TypeError,OverflowError):
            return

    async def source(self):
        # Reuse fixed local producer; never opens a camera or changes its model.
        async with ClientSession(timeout=ClientTimeout(total=.7)) as session:
            async def get(path):
                async with session.get("http://127.0.0.1:8080"+path,allow_redirects=False) as r:
                    if r.status != 200: raise ValueError("source unavailable")
                    raw=await r.content.read(1_000_001)
                    if len(raw)>1_000_000: raise ValueError("large response")
                    obj=json.loads(raw)
                    if not isinstance(obj,dict): raise ValueError("bad response")
                    return obj
            status={}
            status_at=0
            while True:
                try:
                    if time.monotonic()-status_at>=1:
                        status=await get("/status")
                        status_at=time.monotonic()
                    data=await get("/interaction")
                    view=vision_projection(status,data)
                    self.vision=view
                    self.source_ok=view["state"]=="live" and view["count"] is not None
                    if self.source_ok:
                        self.ingest("rdk-x5","people",view["count"],"rdk")
                        self.ingest("rdk-x5","hands",min(128,len(data["hands"])) if isinstance(data.get("hands"),list) else 0,"rdk")
                except Exception:
                    self.source_ok=False
                    self.vision={"state":"unavailable","sampled_at":time.time()}
                    status_at=0
                await asyncio.sleep(.25)

    async def diagnostics(self):
        while True:
            try:
                self.host = await asyncio.to_thread(host_snapshot)
            except Exception:
                LOG.warning("host diagnostics unavailable")
                self.host = {}
            await asyncio.sleep(5)

    async def index(self, request):
        return web.FileResponse(BASE/"index.html",headers={"Cache-Control":"no-store"})

    def api_response(self,data,status=200):
        return web.json_response(data,status=status,headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})

    def public_overview(self):
        # Explicit projection; future telemetry, identifiers, secrets and camera data
        # do not become public merely because another field is added to the bus.
        h=self.host
        now=time.time()
        fresh=type(h.get("sampled_at")) in (float,int) and 0<=now-h["sampled_at"]<=20
        host={}
        if fresh:
            host={"sampled_at":h["sampled_at"],"memory":{k:h.get("memory",{}).get(k) for k in ("MemAvailable","MemTotal")},
                  "disk":{k:h.get("disk",{}).get(k) for k in ("free","total")},
                  "uptime_s":h.get("uptime_s"),
                  "thermal":[{"type":"主机温度","celsius":x["celsius"]} for x in h.get("thermal",[]) if type(x.get("celsius")) in (int,float)]}
        devices=self.bus.snapshot()["devices"]
        return {"host":host,"broker":self.mqtt.is_connected(),"rdk_source":self.source_ok,
                "online_count":sum(bool(x.get("online")) for x in devices),"device_count":len(devices)}
    def browser_sid(self,request):
        return self.auth.session(request.cookies.get(COOKIE))

    async def preview_jpeg(self, mode):
        # Fixed existing producer only. Do not open /dev/video or proxy arbitrary URLs.
        path = {"raw":"/raw.jpg","overlay":"/snapshot.jpg"}[mode]
        async with ClientSession(timeout=ClientTimeout(total=2)) as session:
            async with session.get("http://127.0.0.1:8080"+path,allow_redirects=False) as r:
                if r.status != 200 or r.content_type != "image/jpeg":
                    raise ValueError("preview unavailable")
                if mode == "raw":
                    age = time.monotonic()-float(r.headers.get("X-Capture-Monotonic","nan"))
                else:
                    age = float(r.headers.get("X-Capture-To-Send-Ms","nan"))/1000
                if not math.isfinite(age) or not 0 <= age <= 2:
                    raise ValueError("stale preview")
                body = bytearray()
                async for chunk in r.content.iter_chunked(65536):
                    body.extend(chunk)
                    if len(body)>2_000_000:
                        raise ValueError("preview too large")
                if len(body)<4 or body[:2]!=b"\xff\xd8" or body[-2:]!=b"\xff\xd9":
                    raise ValueError("invalid jpeg")
                return bytes(body)

    def hybrid(self, snap):
        from bus import hybrid_snapshot
        return hybrid_snapshot(snap, self.cfg, self.mqtt.is_connected(), self.source_ok)

    async def api(self,request):
        action=request.match_info["action"]
        sid=self.browser_sid(request)
        if request.method=="GET":
            if action=="vision-preview":
                if not sid: raise web.HTTPUnauthorized()
                if not self.auth.is_admin(sid): raise web.HTTPForbidden()
                mode=request.query.get("mode")
                if mode not in ("raw","overlay"):
                    return self.api_response({"error":"invalid preview mode"},400)
                if self.preview_busy or time.monotonic()-self.preview_last<.4:
                    return self.api_response({"error":"preview busy"},429)
                self.preview_busy=True
                self.preview_last=time.monotonic()
                try:
                    body=await self.preview_jpeg(mode)
                    if self.browser_sid(request)!=sid or not self.auth.is_admin(sid):
                        raise web.HTTPForbidden()
                    return web.Response(body=body,content_type="image/jpeg",headers={
                        "Cache-Control":"no-store, private, max-age=0","X-Content-Type-Options":"nosniff",
                        "Cross-Origin-Resource-Policy":"same-origin"})
                except web.HTTPException:
                    raise
                except Exception:
                    return self.api_response({"error":"preview unavailable or stale"},503)
                finally:
                    self.preview_busy=False
            if action=="overview":
                if not sid and not self.auth.guest_enabled(): raise web.HTTPForbidden()
                return self.api_response(self.public_overview())
            if action=="hybrid":
                if not sid: raise web.HTTPUnauthorized()
                return self.api_response(self.hybrid(self.bus.snapshot()))
            if action in ("snapshot","history"):
                if not sid: raise web.HTTPUnauthorized()
                if action=="snapshot":
                    snap=self.bus.snapshot()
                    snap.update(broker=self.mqtt.is_connected(),rdk_source=self.source_ok,host=self.host,vision=self.vision)
                    snap["hybrid"] = self.hybrid(snap)
                    return self.api_response(snap)
                try:
                    items=self.bus.history_for(request.query.get("device"),request.query.get("signal"),int(request.query.get("limit","120")))
                except (ValueError,TypeError):
                    return self.api_response({"error":"invalid history query"},400)
                return self.api_response({"samples":items,"storage":"volatile","instance":self.bus.instance})
            if action!="status": raise web.HTTPNotFound()
            # Deliberate public projection: no host metrics, names, addresses, signals, or controls.
            guest=self.auth.guest_enabled()
            r=self.api_response({"role":"admin" if self.auth.is_admin(sid) else "operator" if sid else "guest",
                "guest_enabled":guest,"gateway_online":True,"broker_online":self.mqtt.is_connected() if guest else None,
                "admin_configured":bool(self.auth.admin_hash) if sid else False,"persistent":self.auth.persistent if sid else False})
            if sid and self.auth.renew_long(sid):
                r.set_cookie(COOKIE,request.cookies[COOKIE],secure=True,httponly=True,samesite="Strict",path="/",max_age=LONG_SESSION_TTL)
            return r
        if request.headers.get("Origin")!="https://"+request.host or request.content_type!="application/json":
            raise web.HTTPForbidden()
        try:
            data=await request.json()
            if not isinstance(data,dict): raise ValueError()
        except (ValueError,TypeError): raise web.HTTPBadRequest()
        if action in ("login","pair","admin","admin-login","change-password"):
            if self.auth.limited(): return self.api_response({"error":"请稍后再试"},429)
        if action in ("login","pair","admin-login"):
            mode=data.get("duration","week" if data.get("remember") is True else "session")
            if not isinstance(mode,str) or mode not in SESSION_TTLS: raise web.HTTPBadRequest()
            notice=""
            if action=="admin-login" and not self.auth.admin_hash:
                return self.api_response({"error":"管理员密码尚未初始化，请联系设备所有者","code":"admin_not_configured"},403)
            if mode=="long" and not self.auth.persistent:
                mode="session"
                notice="已登录。本机未启用持久化存储，暂时仅保持本次会话。"
            if action=="login":
                token=data.get("token")
                ok=isinstance(token,str) and len(token)<=128 and secrets.compare_digest(token.encode(),self.token.encode())
            elif action=="admin-login": ok=self.auth.check_admin_secret(data.get("secret"))
            else: ok=self.auth.redeem(data.get("code"))
            if not ok:
                message={"admin-login":"管理员密码不正确，请重新输入","login":"网关令牌不正确","pair":"配对码错误或已失效，请向管理员获取新配对码"}[action]
                return self.api_response({"error":message,"code":"invalid_credentials"},403)
            role="admin" if action=="admin-login" else "operator"
            if role=="admin" and mode=="long" and not acceptable_new_password(data.get("secret")):
                mode="session"
                notice="已登录。本次暂不记住；修改初始或简单密码后，重新登录即可长期记住。"
            raw,ttl=self.auth.issue(mode,sid,role=role)
            r=self.api_response({"role":role,"duration":mode,"notice":notice})
            r.set_cookie(COOKIE,raw,secure=True,httponly=True,samesite="Strict",path="/",max_age=ttl if mode!="session" else None)
            return r
        if not sid: raise web.HTTPUnauthorized()
        if action=="logout":
            self.auth.revoke(sid)
            r=self.api_response({"role":"guest"})
            r.set_cookie(COOKIE,"",max_age=0,secure=True,httponly=True,samesite="Strict",path="/")
            return r
        if action=="admin":
            if not self.auth.elevate(sid,data.get("secret")): return self.api_response({"error":"管理员认证失败"},403)
            return self.api_response({"role":"admin","expires_in":300})
        if action=="lock":
            self.auth.lock(sid)
            return self.api_response({"role":"operator"})
        if not self.auth.is_admin(sid): raise web.HTTPForbidden()
        if action=="runtime-mappings":
            try:
                rules=self.bus.set_runtime_mappings(data.get("rules"))
            except (ValueError,TypeError,KeyError) as exc:
                return self.api_response({"error":str(exc)},400)
            return self.api_response({"rules":rules,"persistent":False})
        if action=="change-password":
            if not self.auth.persistent:
                return self.api_response({"error":"尚未启用持久化存储，请联系设备所有者"},503)
            if not self.auth.change_password(sid,data.get("current"),data.get("new")):
                return self.api_response({"error":"当前密码错误，或新密码不符合要求"},403)
            r=self.api_response({"role":"guest","password_changed":True})
            r.set_cookie(COOKIE,"",max_age=0,secure=True,httponly=True,samesite="Strict",path="/")
            return r
        if action=="create-pair":
            return self.api_response({"code":self.auth.new_pair(),"expires_in":180})
        if action=="cancel-pair":
            self.auth.pair=None
            return self.api_response({"ok":True})
        if action=="revoke-others":
            self.auth.revoke_others(sid)
            return self.api_response({"ok":True})
        if action=="guest-setting":
            if type(data.get("enabled")) is not bool: raise web.HTTPBadRequest()
            self.auth.set_guest(data["enabled"])
            return self.api_response({"guest_enabled":self.auth.guest_enabled()})
        raise web.HTTPNotFound()

    async def ws(self, request):
        if not origin_allowed(request.headers.get("Origin"),request.host,self.cfg.get("allowed_origins",[])):
            raise web.HTTPForbidden()
        now = time.monotonic()
        self.last_login = [t for t in self.last_login if now-t<60]
        if len(self.last_login)>=30 or self.peers>=8:
            raise web.HTTPTooManyRequests()
        self.last_login.append(now)
        ws = web.WebSocketResponse(heartbeat=15,max_msg_size=8192)
        await ws.prepare(request)
        self.peers += 1
        try:
            first = await ws.receive(timeout=5)
            sid=None
            if first.type == WSMsgType.TEXT and first.data=="session" and request.headers.get("Origin")=="https://"+request.host:
                sid=self.browser_sid(request)
            legacy=first.type==WSMsgType.TEXT and secrets.compare_digest(first.data.encode(),self.token.encode())
            if not sid and not legacy:
                await ws.close(code=1008,message=b"authentication failed")
                return ws
            await ws.send_json({"type":"ready"})
            while not ws.closed:
                if sid and self.browser_sid(request)!=sid:
                    await ws.close(code=1008,message=b"session expired")
                    break
                snap = self.bus.snapshot()
                snap.update(type="snapshot",broker=self.mqtt.is_connected(),rdk_source=self.source_ok,host=self.host,vision=self.vision)
                snap["hybrid"] = self.hybrid(snap)
                await asyncio.wait_for(ws.send_json(snap),2)
                try:
                    message = await ws.receive(timeout=.5)
                except asyncio.TimeoutError:
                    continue
                if message.type != WSMsgType.TEXT:
                    break
                if sid and self.browser_sid(request)!=sid:
                    await ws.close(code=1008,message=b"session expired")
                    break
                try:
                    data = json.loads(message.data)
                    if data.get("type")!="command":
                        raise ValueError("unknown operation")
                    payload = self.bus.command(data["device"],data["signal"],data["value"])
                    reply = self.send_command(data["device"],data["signal"],payload)
                except (ValueError,KeyError,TypeError,AttributeError,OverflowError) as exc:
                    reply = {"status":"error","error":str(exc)}
                await ws.send_json(dict(reply,type="result"))
                await asyncio.sleep(.1)
        except (asyncio.TimeoutError,ConnectionError):
            pass
        finally:
            self.peers -= 1
            await ws.close()
        return ws

    async def run(self):
        self.loop = asyncio.get_running_loop()
        self.mqtt.connect_async("127.0.0.1",18883,30)
        self.mqtt.loop_start()
        dispatcher = Dispatcher()
        dispatcher.set_default_handler(self.osc_input,needs_reply_address=True)
        server = AsyncIOOSCUDPServer((lan_bind(self.cfg.get("osc_bind","127.0.0.1")),9000),dispatcher,self.loop)
        transport, _ = await server.create_serve_endpoint()
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain("/etc/alan-gateway/server.crt","/etc/alan-gateway/server.key")
        app = web.Application(client_max_size=8192)
        app.router.add_get("/",self.index)
        app.router.add_get("/ws",self.ws)
        app.router.add_get("/api/{action}",self.api)
        app.router.add_post("/api/{action}",self.api)
        runner = web.AppRunner(app)
        await runner.setup()
        sites={}
        if web_interfaces(self.cfg):
            await refresh_web_sites(runner,tls,self.cfg,sites)
            follow=asyncio.create_task(follow_web_interfaces(runner,tls,self.cfg,sites))
        else:
            bind=lan_bind(self.cfg.get("web_bind","127.0.0.1"))
            await web.TCPSite(runner,bind,8780,ssl_context=tls).start()
            follow=None
        tasks = [asyncio.create_task(self.source()), asyncio.create_task(self.diagnostics())]
        if follow is not None: tasks.append(follow)
        try:
            await asyncio.Event().wait()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            await runner.cleanup()
            transport.close()
            self.mqtt.disconnect()
            self.mqtt.loop_stop()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    cfg = json.loads(Path(os.environ.get("ALAN_CONFIG","/etc/alan-gateway/config.json")).read_text())
    asyncio.run(Gateway(cfg).run())
