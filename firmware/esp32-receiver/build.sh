#!/bin/zsh
# Compile only: each run gets a new, space-free build copy and keeps its logs.
set -euo pipefail
umask 077
base="${HARDWARE_WORKSPACE}"
if (( $# )); then
    print -r -- "Usage: $0"
    print -r -- 'Builds migrated SPACE-GROOVE in a new /private/tmp directory. No device access.'
    [[ "$1" == '--help' && $# == 1 ]] && exit 0
    exit 2
fi
source "$base/tools/activate-esp-idf.sh"
export IDF_TARGET=esp32s3
export IDF_COMPONENT_MANAGER=1
build_work=$(mktemp -d /private/tmp/ai-hardware-space-groove.XXXXXX)
print -r -- "Build workspace: $build_work"
trap 'print -r -- "Logs and artifacts retained at: $build_work"' EXIT
source_project="${0:A:h}/firmware"
python - "$source_project" "$build_work" <<'PY'
import hashlib, json, shutil, sys
from pathlib import Path
source, work = map(Path, sys.argv[1:])
ignored = {"host", "reports", "build", "build-wsl", "managed_components", ".git", "__pycache__"}
shutil.copytree(source, work / "firmware", ignore=lambda directory, names: set(names) & ignored)
files = {}
for path in sorted((work / "firmware").rglob("*")):
    if path.is_file():
        relative = path.relative_to(work / "firmware").as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != hashlib.sha256((source / relative).read_bytes()).hexdigest():
            raise SystemExit(f"Copy verification failed: {relative}")
        files[relative] = digest
(work / "input-sha256.json").write_text(json.dumps({"source": str(source), "files": files}, indent=2) + "\n")
print(f"Verified {len(files)} input files; original project remains the source of truth.")
PY
{
    idf.py --version
    python --version
    cmake --version
    ninja --version
    xtensa-esp32s3-elf-gcc --version
    git -C "$IDF_PATH" rev-parse HEAD
    git -C "$IDF_PATH" submodule status --recursive
} > "$build_work/environment.log" 2>&1
python "$IDF_PATH/tools/idf.py" -C "$build_work/firmware" -G Ninja -D DIGUA_POSE_CANDIDATE=${DIGUA_POSE_CANDIDATE:-OFF} build 2>&1 | tee "$build_work/build.log"
python "$IDF_PATH/tools/idf.py" -C "$build_work/firmware" size 2>&1 | tee "$build_work/size.log"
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
