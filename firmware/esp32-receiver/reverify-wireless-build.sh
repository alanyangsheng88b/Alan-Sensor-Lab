#!/bin/zsh
set -euo pipefail
source "${HARDWARE_WORKSPACE}/tools/activate-esp-idf.sh"
export IDF_TARGET=esp32s3
export IDF_COMPONENT_MANAGER=1
build_work="/private/tmp/ai-hardware-space-groove.IIPVZ3"
python "$IDF_PATH/tools/idf.py" -C "$build_work/firmware" -G Ninja build
python "$IDF_PATH/tools/idf.py" -C "$build_work/firmware" size > "$build_work/size.log" 2>&1
python -m esptool --chip esp32s3 image_info "$build_work/firmware/build/space_groove.bin" > "$build_work/image-info.log" 2>&1
python - "$build_work" <<'PY'
import hashlib, json, os, subprocess, sys
from pathlib import Path
import yaml
work = Path(sys.argv[1])
inputs = json.loads((work / "input-sha256.json").read_text())
source = Path(inputs["source"])
for relative, digest in inputs["files"].items():
    if hashlib.sha256((source / relative).read_bytes()).hexdigest() != digest:
        raise SystemExit(f"Source changed during build: {relative}")
lock = yaml.safe_load((work / "firmware/dependencies.lock").read_text())
assert lock["dependencies"]["idf"]["version"] == "5.4.1"
assert lock["dependencies"]["lvgl/lvgl"]["version"] == "8.4.0"
assert lock["target"] == "esp32s3"
expected_lvgl = "d7c1ac037ae6e85d94897f807d6e7ba0946a83e720074fc95a4f6241da9f9f53"
assert lock["dependencies"]["lvgl/lvgl"]["component_hash"] == expected_lvgl
assert (work / "firmware/managed_components/lvgl__lvgl/.component_hash").read_text().strip() == expected_lvgl
assert not subprocess.check_output(["git", "-C", os.environ["IDF_PATH"], "status", "--porcelain"], text=True).strip()
artifacts = {}
for relative in ["space_groove.bin", "space_groove.elf", "bootloader/bootloader.bin", "partition_table/partition-table.bin"]:
    path = work / "firmware/build" / relative
    artifacts[relative] = {"bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
result = {"status": "PASS", "source": str(source), "build_workspace": str(work), "idf_path": os.environ["IDF_PATH"], "idf": "5.4.1", "lvgl": "8.4.0", "target": lock["target"], "source_unchanged": True, "artifacts": artifacts}
(work / "result.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result, indent=2))
PY
