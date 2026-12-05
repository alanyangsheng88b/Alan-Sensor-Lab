"""DGC4 bounded authenticated control, independent from DGP3 pose datagrams."""
import hashlib
import hmac
import json
import struct

HEADER = struct.Struct('<4sBBH16s16s')
MAX_PACKET = 1200
REQUEST, REPLY, STATE = 1, 2, 3


def _pairs(items):
    result = {}
    for k, v in items:
        if k in result:
            raise ValueError('duplicate JSON field')
        result[k] = v
    return result


def encode(kind, session, request_id, payload, key):
    if len(key) != 32 or kind not in (REQUEST, REPLY, STATE):
        raise ValueError('key/kind')
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    sid, rid = bytes.fromhex(session), bytes.fromhex(request_id)
    if len(sid) != 16 or len(rid) != 16:
        raise ValueError('session/request ID')
    prefix = HEADER.pack(b'DGC4', 4, kind, len(body), sid, rid) + body
    if len(prefix) + 32 > MAX_PACKET:
        raise ValueError('packet too large')
    return prefix + hmac.digest(key, prefix, 'sha256')


def decode(packet, key):
    if len(key) != 32 or not HEADER.size + 32 <= len(packet) <= MAX_PACKET:
        raise ValueError('packet/key length')
    magic, version, kind, size, sid, rid = HEADER.unpack_from(packet)
    if magic != b'DGC4' or version != 4 or kind not in (REQUEST, REPLY, STATE) or size != len(packet)-HEADER.size-32:
        raise ValueError('header')
    if not hmac.compare_digest(packet[-32:], hmac.digest(key, packet[:-32], 'sha256')):
        raise ValueError('authentication')
    payload = json.loads(packet[HEADER.size:-32], object_pairs_hook=_pairs,
                         parse_constant=lambda x: (_ for _ in ()).throw(ValueError('nonfinite JSON')))
    if not isinstance(payload, dict):
        raise ValueError('object required')
    return kind, sid.hex(), rid.hex(), payload


def request_digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


class Lease:
    """Only an endpoint recently authenticated by original count ACK may control."""
    def __init__(self):
        self.session = None
        self.host = None
        self.until = 0.

    def refresh(self, status, now):
        self.until = 0.
        w = status.get('wireless', {})
        age = w.get('ack_age_s')
        if (w.get('esp_online') is True and isinstance(age, (int, float)) and 0 <= age < 3
                and isinstance(w.get('session'), str) and len(w['session']) == 32):
            try:
                if len(bytes.fromhex(w['session'])) != 16:
                    return
            except ValueError:
                return
            self.session, self.host, self.until = w['session'], w.get('esp_host'), now + 3-age
        else:
            self.until = 0.

    def accepts(self, addr, session, now):
        return bool(self.host and addr == (self.host, 37867) and session == self.session and now < self.until)
