"""Mac-local operator annotations; never touches the RDK learning database."""
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

MAX_RECORDS = 200

def _clean(value, limit, required=False):
    if not isinstance(value, str):
        raise ValueError("字段必须是文字")
    value = value.strip()
    if len(value) > limit or any(ord(ch) < 32 for ch in value):
        raise ValueError("输入过长或包含控制字符")
    if required and not value:
        raise ValueError("必填字段不能为空")
    return value

def read_store(path):
    path = Path(path)
    if not path.exists():
        return {"people": {}, "records": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("people"), dict) or not isinstance(data.get("records"), list):
        raise ValueError("本机记录格式不正确；没有覆盖原记录")
    return data

def _write(path, data):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.stat().st_mode & 0o077:
        raise PermissionError("私有目录权限过宽，拒绝写入")
    fd, temp = tempfile.mkstemp(prefix=".alan-annotations-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

def save_person(path, person_id, person_name):
    pid = _clean(person_id, 64, True)
    name = _clean(person_name, 80, True)
    data = read_store(path)
    if len(data["people"]) >= 100 and pid not in data["people"]:
        raise ValueError("人物已达到100条上限")
    data["people"][pid] = name
    _write(path, data)
    return data

def add_record(path, person_id, pose, note, fps=None):
    pid = _clean(person_id, 64)
    pose = _clean(pose, 100, True)
    note = _clean(note, 1000)
    data = read_store(path)
    value = float(fps) if isinstance(fps, (int, float)) and not isinstance(fps, bool) else None
    if value is not None and not 0 <= value <= 300:
        value = None
    data["records"].insert(0, {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "person_id": pid,
        "person_name": data["people"].get(pid, ""),
        "pose": pose,
        "note": note,
        "fps": value,
    })
    data["records"] = data["records"][:MAX_RECORDS]
    _write(path, data)
    return data
