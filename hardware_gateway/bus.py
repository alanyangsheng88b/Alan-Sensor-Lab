"""Small bounded signal registry and explicit, range-checked command routing."""
import math
import re
import time
import uuid
from collections import deque

NAME = re.compile(r"^[A-Za-z0-9_-]{1,48}$")

def name(value):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError("invalid device/signal name")
    return value

def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) > 1e9:
        raise ValueError("invalid numeric signal")
    return float(value)

class Bus:
    def __init__(self, config):
        self.config = config
        self.signals = {}
        self.devices = {}
        self.last_command = {}
        self.acks = {}
        self.pending = {}
        self.sequence = 0
        self.instance = uuid.uuid4().hex
        self.history = deque(maxlen=2048)
        self.runtime_mappings = []

    def ingest(self, device, signal, value, transport, *, retained=False):
        device, signal, value = name(device), name(signal), number(value)
        key = (device, signal)
        if (device not in self.devices and len(self.devices) >= 128) or (key not in self.signals and len(self.signals) >= 1024):
            raise ValueError("registry full")
        now = time.time()
        if not retained:
            self.devices[device] = {"device":device,"transport":transport,"last_seen":now}
        elif device not in self.devices:
            self.devices[device] = {"device":device,"transport":transport,"last_seen":0}
        self.sequence += 1
        self.signals[key] = {"device":device,"signal":signal,"value":value,"transport":transport,
                             "timestamp":now,"sequence":self.sequence,"retained":retained}
        if not retained:
            self.history.append(dict(self.signals[key]))
        return self.signals[key]

    def command(self, device, signal, value):
        device, signal, value = name(device), name(signal), number(value)
        limits = self.config.get("commands", {}).get(device, {}).get(signal)
        if limits is None or not number(limits[0]) <= value <= number(limits[1]):
            raise ValueError("command is not allowed or outside configured range")
        seen = self.devices.get(device, {})
        if seen.get("transport") != "mqtt" or time.time() - seen.get("last_seen", 0) > 15:
            raise ValueError("MQTT device is not online")
        key = (device, signal)
        now = time.monotonic()
        if now - self.last_command.get(key, -100) < .1:
            raise ValueError("command rate limited")
        self.last_command[key] = now
        # Track only the latest request per allowed channel; expire late acknowledgements.
        self.pending = {k:v for k,v in self.pending.items() if v[1] >= now}
        if key not in self.pending and len(self.pending) >= 1024:
            raise ValueError("pending registry full")
        request_id = uuid.uuid4().hex
        self.pending[key] = (request_id, now + 10)
        return {"request_id":request_id, "value":value,"sent_at":time.time(),"ttl_ms":1000}

    def mapped(self, item):
        if item["retained"]:
            return
        for rule in [*self.config.get("mappings", []), *self.runtime_mappings]:
            if (rule["source"], rule.get("transport","mqtt")) != (item["device"]+"/"+item["signal"], item["transport"]):
                continue
            try:
                lo, hi = map(number,rule["input"])
                a,b = map(number,rule["output"])
                if hi <= lo:
                    continue
                ratio = max(0.,min(1.,(item["value"]-lo)/(hi-lo)))
                device, signal = rule["target"].split("/")
                yield device, signal, self.command(device,signal,a+(b-a)*ratio)
            except (ValueError, KeyError, TypeError):
                continue

    def ack(self, device, signal, payload):
        name(device); name(signal)
        request_id = payload.get("request_id")
        if not isinstance(request_id,str) or not re.fullmatch(r"[a-f0-9]{32}",request_id):
            raise ValueError("bad request id")
        status = payload.get("status")
        if status not in ("applied","rejected"):
            raise ValueError("bad ack")
        if device not in self.devices:
            raise ValueError("unknown device")
        key = (device,signal)
        if key not in self.acks and len(self.acks) >= 1024:
            raise ValueError("ack registry full")
        pending = self.pending.get(key)
        if pending is None or pending[0] != request_id or pending[1] < time.monotonic():
            raise ValueError("unmatched or expired ack")
        del self.pending[key]
        self.acks[key] = {"device":device,"signal":signal,"request_id":request_id,"status":status,"timestamp":time.time()}

    def history_for(self, device, signal, limit=120):
        name(device); name(signal)
        if type(limit) is not int or not 1 <= limit <= 240:
            raise ValueError("invalid limit")
        return [dict(x) for x in self.history if x["device"] == device and x["signal"] == signal][-limit:]

    def set_runtime_mappings(self, rules):
        # Volatile additions only. Never change provisioned command ACLs or mappings.
        if not isinstance(rules, list) or len(rules) > 8:
            raise ValueError("at most eight temporary rules")
        validated = []
        occupied = {r.get("target") for r in self.config.get("mappings", [])}
        for rule in rules:
            if not isinstance(rule, dict) or set(rule) != {"source","transport","input","target","output"}:
                raise ValueError("invalid rule")
            source, target = rule["source"], rule["target"]
            if not isinstance(source, str) or not isinstance(target, str):
                raise ValueError("invalid channel")
            sd, ss = map(name, source.split("/"))
            td, ts = map(name, target.split("/"))
            transport = rule["transport"]
            item = self.signals.get((sd, ss))
            if transport not in ("rdk","osc") or not item or item["transport"] != transport or item["retained"] or not 0 <= time.time()-item["timestamp"] <= 15:
                raise ValueError("select a known live RDK or OSC source")
            limits = self.config.get("commands", {}).get(td, {}).get(ts)
            if limits is None or target in occupied or sd == td:
                raise ValueError("target not allowed or already mapped")
            if any(not isinstance(rule[k], list) or len(rule[k]) != 2 for k in ("input","output")):
                raise ValueError("invalid range")
            lo, hi = map(number, rule["input"])
            a, b = map(number, rule["output"])
            if hi <= lo or not all(number(limits[0]) <= x <= number(limits[1]) for x in (a,b)):
                raise ValueError("range outside authorized limits")
            occupied.add(target)
            validated.append({"source":source,"transport":transport,"input":[lo,hi],"target":target,"output":[a,b]})
        self.runtime_mappings = validated
        return [dict(r) for r in validated]

    def snapshot(self):
        now = time.time()
        return {"instance":self.instance,"sequence":self.sequence,
                "devices":[dict(d,online=now-d["last_seen"]<=15) for d in self.devices.values()],
                "signals":list(self.signals.values()),"acks":list(self.acks.values()),
                "commands":self.config.get("commands",{}),"mappings":[*self.config.get("mappings",[]),*self.runtime_mappings],"runtime_mappings":self.runtime_mappings}
