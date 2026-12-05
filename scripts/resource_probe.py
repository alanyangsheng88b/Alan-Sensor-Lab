"""Read only the explicitly selected process and its children, never environments."""
import argparse,json,os,time
from pathlib import Path

def snapshot(root):
 result={};todo=[root];children={}
 for item in Path('/proc').glob('[0-9]*/stat'):
  try:
   text=item.read_text();ppid=int(text[text.rfind(')')+2:].split()[1]);children.setdefault(ppid,[]).append(int(item.parent.name))
  except (OSError,ValueError,IndexError):pass
 while todo:
  pid=todo.pop();p=Path('/proc')/str(pid)
  try:
   row=(p/'stat').read_text();fields=row[row.rfind(')')+2:].split()
   result[pid]={'cpu_s':(int(fields[11])+int(fields[12]))/os.sysconf('SC_CLK_TCK'),'rss_kib':next(int(x.split()[1]) for x in (p/'status').read_text().splitlines() if x.startswith('VmRSS:'))}
   todo.extend(children.get(pid,[]))
  except (OSError,ValueError,StopIteration):pass
 return result

def main():
 p=argparse.ArgumentParser();p.add_argument('--pid',type=int,action='append',required=True);p.add_argument('--seconds',type=float,default=15);a=p.parse_args()
 before={i:snapshot(i) for i in a.pid};start=time.monotonic();time.sleep(a.seconds);elapsed=time.monotonic()-start;report={}
 for pid,old in before.items():
  new=snapshot(pid);shared=old.keys()&new.keys()
  report[str(pid)]={'sample_seconds':elapsed,'processes':len(new),'cpu_percent_one_core':sum(max(0,new[k]['cpu_s']-old[k]['cpu_s']) for k in shared)/elapsed*100,'sum_rss_kib':sum(x['rss_kib'] for x in new.values()),'rss_note':'sum of per-process RSS; shared memory may be counted more than once'}
 print(json.dumps(report))
if __name__=='__main__':main()
