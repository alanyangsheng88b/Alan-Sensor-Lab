"""Read-only business comparison; optional consistent private backups, no merging."""
import argparse,json,sqlite3,time
from pathlib import Path
TABLES=['profiles','appearances','identity_feedback','action_samples','action_feedback','action_versions','version_samples']

def compare(old,new):
 result={}
 for name in TABLES:
  columns=[r[1] for r in old.execute('pragma table_info('+name+')')]
  newer={r[1] for r in new.execute('pragma table_info('+name+')')}
  if not columns or not set(columns)<=newer:raise ValueError('incompatible business schema: '+name)
  fields=','.join('"'+n.replace('"','""')+'"' for n in columns)
  rows=[db.execute('select '+fields+' from '+name+' order by '+fields).fetchall() for db in [old,new]]
  result[name]={'old_rows':len(rows[0]),'retained_rows':len(rows[1]),'common_columns_equal':rows[0]==rows[1]}
 old_settings=dict(old.execute('select key,value from settings'));new_settings=dict(new.execute('select key,value from settings'))
 result['settings']={'common_columns_equal':all(new_settings.get(k)==v for k,v in old_settings.items())}
 return result

def main():
 p=argparse.ArgumentParser();p.add_argument('--old',type=Path,required=True);p.add_argument('--retained',type=Path,required=True);p.add_argument('--backup-directory',type=Path);a=p.parse_args()
 connections=[sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True,timeout=2) for path in [a.old,a.retained]]
 try:
  for d in connections:
   d.execute('BEGIN')
   if d.execute('pragma integrity_check').fetchone()[0]!='ok' or d.execute('pragma foreign_key_check').fetchone():raise ValueError('database integrity failed')
  report=compare(*connections);print(json.dumps(report),flush=True)
  if not all(x['common_columns_equal'] for x in report.values()):raise ValueError('business data diverged; no automatic overwrite')
  if a.backup_directory:
   a.backup_directory.mkdir(parents=True,exist_ok=False,mode=0o700)
   for name,source in zip(['v45','v46'],connections):
    target=a.backup_directory/(name+'.sqlite3');dest=sqlite3.connect(target);source.backup(dest)
    if dest.execute('pragma integrity_check').fetchone()[0]!='ok':raise ValueError('backup integrity failed')
    dest.close();target.chmod(0o600)
 finally:
  for d in connections:d.close()
if __name__=='__main__':main()
