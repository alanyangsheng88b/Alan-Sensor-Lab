#!/usr/bin/env python3
"""One command local candidate acceptance; records real subprocess exit codes."""
from pathlib import Path
import json
import subprocess
import sys

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent.parent
OUT = ROOT/'validation/2026-10-30-pose-v46'


def main():
    py = str(BASE/'.venv/bin/python')
    commands = [
        ('storage', [py, '-m', 'unittest', 'discover', '-s', str(BASE), '-p', 'test_storage.py', '-v']),
        ('ime', [py, str(BASE/'test_ime.py')]),
        ('dma', [py, str(BASE/'test_dma.py')]),
        ('candidate', [py, '-m', 'unittest', 'discover', '-s', str(BASE/'rdk'), '-p', 'test_*.py', '-v']),
        ('ui', [py, str(BASE/'test_ui.py')]),
        ('pose', [str(ROOT/'.venv/bin/python'), '-m', 'unittest', 'pose.test_pose', 'pose.test_v3']),
        ('core', [str(ROOT/'.venv/bin/python'), '-m', 'unittest', 'discover', '-s', 'tests']),
        ('memory', [str(ROOT/'.venv/bin/python'), '-m', 'unittest', 'discover', '-s', 'scene_memory/tests']),
        ('cafe', [str(ROOT/'.venv/bin/python'), '-m', 'unittest', 'discover', '-s', 'scene_memory/cafe', '-p', 'test_*.py']),
    ]
    result = []
    for name, cmd in commands:
        run = subprocess.run(cmd, cwd=ROOT, capture_output=True)
        (OUT/('verify-'+name+'.log')).write_bytes(run.stdout+run.stderr)
        result.append({'suite': name, 'status': 'PASS' if run.returncode == 0 else 'FAIL', 'returncode': run.returncode})
        print(name, result[-1]['status'], flush=True)
    (OUT/'verify.json').write_text(json.dumps(result, indent=2)+'\n')
    return int(any(r['returncode'] for r in result))


if __name__ == '__main__':
    sys.exit(main())
