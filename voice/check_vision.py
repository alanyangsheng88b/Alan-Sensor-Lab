#!/usr/bin/env python3
"""Capture validation only: no VLM, no upload and no image files."""
import argparse,json
from vision import SceneReader,VisionError

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--base-url',default='http://127.0.0.1:8080');a=p.parse_args()
 try:
  frame=SceneReader(a.base_url).capture()
  print(json.dumps({k:v for k,v in frame.items() if k not in ('jpeg','_status','received_monotonic')},ensure_ascii=False,indent=2))
 except VisionError as e:
  print(json.dumps({'error_code':e.code,'message':e.message},ensure_ascii=False));raise SystemExit(1)
if __name__=='__main__':main()
