#!/usr/bin/env python3
"""One saved RDK /status -> serial frame. Default dry-run; no hardware access."""
import argparse, json, os, re, select, termios, time

def convert(status, seq, simulated):
    if type(seq) is not int or not 0 <= seq <= 4294967295:
        raise ValueError("seq outside uint32")
    received = status.get("mac_received_unix")
    wrapper_source = None
    if "payload" in status:
        if status.get("returncode") != 0 or status.get("error"):
            raise ValueError("RDK collection failed")
        wrapper_source = status.get("source")
        status = status["payload"]
        if not isinstance(status, dict): raise ValueError("RDK payload must be an object")
    if status.get("error"): raise ValueError("RDK status contains error")
    # Do not invent a detector schema: use explicit people/count or detections list.
    detections = status.get("detections")
    people = status.get("people", status.get("person_count"))
    if people is None and isinstance(detections, list):
        people = sum(d.get("name", d.get("label", d.get("class_name"))) == "person" for d in detections)
    if people is None:
        raise ValueError("missing people/person_count/detections; inspect detector schema")
    stay = status.get("avg_stay_s", 0)
    frames = status.get("frames", 0)
    for name, value, bound in (("people", people, 9999), ("avg_stay_s", stay, 864000), ("frames", frames, 4294967295)):
        if type(value) is not int or not 0 <= value <= bound:
            raise ValueError(name + " invalid")
    source = wrapper_source or status.get("source", "RDK saved /status (origin not independently verified)")
    return {"seq": seq, "source": source, "frames": frames,
            "published_unix": status.get("published_unix"), "mac_received_unix": received, "simulated": simulated,
            "frame": f"SG1 {seq} {people} {stay} {int(simulated)} {frames}\n"}

def send_fd(fd, event, timeout=3):
    os.write(fd, event["frame"].encode("ascii"))
    deadline = time.monotonic()+timeout
    buf = b""
    pattern = re.compile(rb"(?:^|\n)SGACK1 " + str(event["seq"]).encode() + rb" APPLIED\r?\n")
    while time.monotonic() < deadline:
        ready, _, _ = select.select([fd], [], [], max(0, deadline-time.monotonic()))
        if not ready: break
        chunk = os.read(fd, 1024)
        if not chunk: break
        buf = (buf+chunk)[-8192:]
        if pattern.search(buf):
            return {"ack": f"SGACK1 {event['seq']} APPLIED", "meaning": "sg_apply_space called; physical display unverified"}
    raise TimeoutError("matching ACK not received")

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("status_json")
    ap.add_argument("--seq", type=int, required=True)
    ap.add_argument("--simulated", action="store_true", help="mark supplied event as synthetic")
    ap.add_argument("--port", help="explicit hardware access; only after firmware flashing approval")
    args = ap.parse_args()
    event = convert(json.load(open(args.status_json)), args.seq, args.simulated)
    event["mode"] = "hardware" if args.port else "dry-run"
    print(json.dumps(event, ensure_ascii=False), flush=True)
    if not args.port: return
    # O_NOCTTY, no ioctl(DTR/RTS), no reset/flush operation. Driver open behavior still needs hardware verification.
    fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attr = termios.tcgetattr(fd)
        attr[0] = attr[1] = attr[3] = 0
        attr[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attr[4] = attr[5] = termios.B115200
        attr[6][termios.VMIN] = 0; attr[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attr)
        print(json.dumps(send_fd(fd, event)))
    finally: os.close(fd)
if __name__ == "__main__": main()
