"""RDK gateway: independent of camera/SSH; all bus state belongs to the asyncio loop."""
import asyncio
import json
import ipaddress
import fcntl
import socket
import struct
from urllib.parse import urlsplit
import logging
import os
from pathlib import Path
import secrets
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
        self.loop = None
        self.peers = 0
        self.token = cfg["web_token"]
        if len(self.token) < 32:
            raise ValueError("web token too short")
        self.last_login = []
        self.host = {}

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
        # Read only aggregate values from existing loopback service, no camera ownership.
        async with ClientSession(timeout=ClientTimeout(total=.7)) as session:
            while True:
                self.source_ok = False
                try:
                    async with session.get("http://127.0.0.1:8080/interaction") as r:
                        r.raise_for_status()
                        raw = await r.content.read(1_000_001)
                        if len(raw)>1_000_000:
                            raise ValueError("large response")
                        data = json.loads(raw)
                    if not data.get("active") or data.get("stale") or not 0 <= time.time()-data.get("updated_at",0) <= 1:
                        raise ValueError("stale source")
                    self.ingest("rdk-x5","people",data["count"],"rdk")
                    self.ingest("rdk-x5","hands",len(data.get("hands",[])),"rdk")
                    self.source_ok = True
                except (Exception,) as exc:
                    if isinstance(exc, asyncio.CancelledError):
                        raise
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
            if first.type != WSMsgType.TEXT or not secrets.compare_digest(first.data,self.token):
                await ws.close(code=1008,message=b"authentication failed")
                return ws
            await ws.send_json({"type":"ready"})
            while not ws.closed:
                snap = self.bus.snapshot()
                snap.update(type="snapshot",broker=self.mqtt.is_connected(),rdk_source=self.source_ok,host=self.host)
                await asyncio.wait_for(ws.send_json(snap),2)
                try:
                    message = await ws.receive(timeout=.5)
                except asyncio.TimeoutError:
                    continue
                if message.type != WSMsgType.TEXT:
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
