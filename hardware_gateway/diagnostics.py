"""Read-only, bounded host diagnostics. Never reads credentials or executes commands."""
from pathlib import Path
import shutil
import time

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
    return out
