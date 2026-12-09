"""Read-only, bounded host diagnostics. Never reads credentials or executes commands."""
from pathlib import Path
import shutil
import time
import os
import math
import re
import hashlib
from collections import deque

def read(path):
    try:
        return Path(path).read_text()[:8192].strip()
    except OSError:
        return None

def snapshot():
    out = {"sampled_at":time.time(), "kernel":None, "uptime_s":None,
           "memory":{}, "disk":{}, "thermal":[], "interfaces":[]}
    out["kernel"] = read("/proc/sys/kernel/osrelease")
    try:
        out["uptime_s"] = float(read("/proc/uptime").split()[0])
    except (ValueError, AttributeError, IndexError):
        pass
    mem = read("/proc/meminfo") or ""
    for line in mem.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] in ("MemTotal:", "MemAvailable:"):
            try:
                out["memory"][parts[0][:-1]] = int(parts[1])*1024
            except ValueError:
                pass
    try:
        d = shutil.disk_usage("/")
        out["disk"] = {"total":d.total,"free":d.free}
    except OSError:
        pass
    for p in sorted(Path("/sys/class/thermal").glob("thermal_zone*"))[:32]:
        try:
            t = int(read(p/"temp")) / 1000
            out["thermal"].append({"name":p.name,"type":read(p/"type"),"celsius":t})
        except (ValueError, TypeError):
            continue
    for p in sorted(Path("/sys/class/net").glob("*"))[:64]:
        out["interfaces"].append({"name":p.name,"state":read(p/"operstate")})
    out["assets"] = inventory(out)
    out["asset_history"] = inventory_history(out["assets"],out["sampled_at"])
    out["camera_link"] = _CAMERA.update(scan_usb_video(),out["sampled_at"])
    return out

# Fixed, read-only Linux inventory. Never opens /dev nodes, scans buses or writes sysfs.
# Identifiers are kernel-enumeration identities, not immutable hardware serials.
_HISTORY = deque(maxlen=60)

def entries(root, pattern="*"):
    try:
        return sorted(Path(root).glob(pattern))[:32]
    except OSError:
        return []

def integer(path):
    try:
        return int(read(path))
    except (TypeError, ValueError):
        return None

def inventory(host, sysroot=Path("/sys"), procroot=Path("/proc")):
    sysroot, procroot = Path(sysroot), Path(procroot)
    assets = []
    def add(id, kind, label, origin, values=None, metrics=None, note=""):
        if len(assets) >= 128: return
        assets.append({"id":id, "kind":kind, "label":str(label)[:100],
            "origin":origin, "state":"detected", "access":"read_only",
            "values":values or {}, "metrics":metrics or {}, "note":note})
    model = read(procroot/"device-tree/model")
    add("host:board","board", (model or "Linux Gateway").replace("\x00",""), "device-tree",
        {"kernel":host.get("kernel"),"logical_cpus":os.cpu_count(),"uptime_s":host.get("uptime_s")},
        {"uptime_s":{"unit":"s","value":host.get("uptime_s")}}, "系统资源；不提供远程关机、重启或任意 Shell。")
    for name, obj, free_key, total_key in (("memory",host.get("memory",{}),"MemAvailable","MemTotal"),("storage",host.get("disk",{}),"free","total")):
        free,total=obj.get(free_key),obj.get(total_key)
        pct=round((1-free/total)*100,2) if isinstance(free,int) and isinstance(total,int) and 0<=free<=total and total>0 else None
        add("host:"+name,name,{"memory":"RAM","storage":"Root filesystem"}[name],"host",
            {"total_bytes":total,"available_bytes":free},{"usage":{"unit":"%","value":pct}})
    for x in host.get("thermal",[])[:32]:
        add("thermal:"+x["name"],"thermal",x.get("type") or x["name"],"thermal",
            {},{"temperature":{"unit":"°C","value":x.get("celsius")}}, "芯片热区，不代表环境温度传感器。")
    for p in entries(sysroot/"class/leds"):
        value, maximum=integer(p/"brightness"),integer(p/"max_brightness")
        trigger=read(p/"trigger") or ""
        active=next((v[1:-1] for v in trigger.split() if v.startswith("[") and v.endswith("]")),None)
        add("led:"+p.name,"led",p.name,"leds",{"trigger":active,"max_brightness":maximum},
            {"brightness":{"unit":"","value":value}}, "当前 LED 由驱动管理；仅观察，未授权写入。亮度不等于实测光输出。")
    for p in entries(sysroot/"class/input","event*"):
        label=read(p/"device/name")
        if not label: continue
        low=label.lower()
        kind="button" if any(x in low for x in ("button","gpio-keys","pwrkey","power key")) else "input"
        add("input:"+p.name,kind,label,"input",{"event_node":p.name},note="仅发现输入接口，不读取按键或键盘事件。")
    for p in entries(sysroot/"class/video4linux","video*"):
        label=read(p/"name") or p.name
        # A V4L2 node is not necessarily a camera (ISP/codec/metadata).
        try:
            usb=any(q.name.startswith("usb") and q.name[3:].isdigit() for q in p.resolve().parents)
        except (OSError, RuntimeError):
            usb=False
        add("video:"+p.name,"video",label,"video4linux",{"node":p.name,"usb_path":usb},
            note="视频节点，不等于独立摄像头；未打开设备或验证视频流。")
    for p in entries(sysroot/"bus/iio/devices","iio:device*"):
        add("iio:"+p.name,"sensor",read(p/"name") or p.name,"iio",note="已枚举传感器驱动；型号和量程未核实，不主动读取通道。")
    for kind,folder,pattern in (
        ("gpio","class/gpio","gpiochip*"),("gpio","bus/gpio/devices","gpiochip*"),
        ("i2c","class/i2c-adapter","i2c-*"),("spi","class/spi_master","spi*"),
        ("pwm","class/pwm","pwmchip*"),("audio","class/sound","card*"),
        ("display","class/drm","card*-*")):
        for p in entries(sysroot/folder,pattern):
            id=kind+":"+p.name
            if any(x["id"]==id for x in assets): continue
            add(id,kind,read(p/"name") or p.name,kind,
                {"status":read(p/"status")} if kind=="display" else {},
                note="已枚举内核接口；不表示连接了外设，不执行探测写入或配置变更。")
    for x in host.get("interfaces",[])[:32]:
        add("net:"+x["name"],"network",x["name"],"net",{"operstate":x.get("state")},
            note="接口存在与链路在线是不同状态；网络设置保持冻结。")
    return assets

def inventory_history(assets, timestamp, history=None):
    # One bounded sample per diagnostics pass. Only numeric telemetry, no input events.
    history = _HISTORY if history is None else history
    sample={}
    for asset in assets:
        for key,m in asset["metrics"].items():
            value=m["value"]
            if type(value) in (int,float) and math.isfinite(value):
                sample[asset["id"]+"/"+key]=value
    history.append({"timestamp":timestamp,"values":sample})
    return list(history)

# USB physical port path is a Linux topology address, not a chassis port number.
_USB_DEVICE = re.compile(r"\d+-\d+(?:\.\d+)*\Z")
_USB_INTERFACE = re.compile(r"(\d+-\d+(?:\.\d+)*):\d+\.\d+\Z")

def scan_usb_video(sysroot=Path("/sys")):
    root=Path(sysroot)
    try:
        children=sorted((root/"bus/usb/devices").iterdir())
        if len(children)>256:
            return None
    except OSError:
        return None
    uvc=set()
    nodes={}
    for p in children:
        match=_USB_INTERFACE.fullmatch(p.name)
        if match and (read(p/"bInterfaceClass") or "").lower()=="0e":
            uvc.add(match.group(1))
    try:
        videos=sorted((root/"class/video4linux").iterdir())
        if len(videos)>128:
            return None
    except FileNotFoundError:
        videos=[]
    except OSError:
        return None
    for p in videos:
        if not re.fullmatch(r"video\d+",p.name):
            continue
        try:
            address=next((q.name for q in p.resolve(strict=True).parents if _USB_DEVICE.fullmatch(q.name)),None)
        except (OSError,RuntimeError):
            continue
        if address:
            nodes.setdefault(address,[]).append(p.name)
    items=[]
    for p in children:
        if not _USB_DEVICE.fullmatch(p.name) or p.name not in uvc|set(nodes):
            continue
        vid,pid=read(p/"idVendor"),read(p/"idProduct")
        if not vid or not pid or not re.fullmatch(r"[0-9a-fA-F]{4}",vid) or not re.fullmatch(r"[0-9a-fA-F]{4}",pid):
            continue
        serial=read(p/"serial")
        product=(read(p/"product") or "USB 视频设备")[:100]
        identity=vid.lower()+":"+pid.lower()
        # Keep raw serial and identity fingerprint inside this process only.
        if serial:
            identity+=":"+hashlib.sha256(serial.encode()).hexdigest()
        items.append({"identity":identity,"has_serial":bool(serial),"path":p.name,"product":product,
            "vid_pid":vid.lower()+":"+pid.lower(),"nodes":nodes.get(p.name,[])[:16],
            "devnum":integer(p/"devnum"),"speed_mbps":read(p/"speed")})
    return items

class CameraTracker:
    """Track one expected USB video device in this Gateway process.
    Without a serial, only model-level correlation is possible.
    Never pick a candidate when multiple devices are ambiguous.
    """
    def __init__(self):
        self.expected=None
        self.last=None
        self.previous=None
        self.events=deque(maxlen=24)
    def update(self,items,timestamp):
        current=None
        state="unknown"
        if items is not None:
            if self.expected is None:
                if len(items)==1:
                    self.expected=items[0]["identity"]
                else:
                    state="waiting" if not items else "ambiguous"
            if self.expected is not None:
                matches=[x for x in items if x["identity"]==self.expected]
                if len(matches)==1:
                    current=matches[0]
                    state="video_nodes" if current["nodes"] else "usb_only"
                elif len(matches)>1:
                    state="ambiguous"
                else:
                    state="disconnected"
        def public(x):
            return {k:x[k] for k in ("path","product","vid_pid","nodes","speed_mbps","has_serial")} if x else None
        if current:
            key=(state,current["path"],current["devnum"])
        else:
            key=(state,None,None)
        if key!=self.previous:
            event=state
            if current and self.last:
                if current["path"]!=self.last["path"]:
                    event="port_changed"
                elif current["devnum"]!=self.last["devnum"] or (self.previous and self.previous[0]=="disconnected"):
                    event="reenumerated"
            self.events.append({"state":event,"timestamp":timestamp,"path":current["path"] if current else (self.last["path"] if self.last else None)})
            self.previous=key
        if current:
            self.last=current
        return {"state":state,"current":public(current),"last":public(self.last),
            "candidate_count":len(items) if items is not None else None,
            "events":list(self.events),"sampled_at":timestamp,
            "identity_scope":"serial" if self.last and self.last["has_serial"] else "model_only" if self.last else "unbound"}

_CAMERA=CameraTracker()
