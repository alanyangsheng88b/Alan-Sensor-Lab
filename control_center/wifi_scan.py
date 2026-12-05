"""Pure parser for nmcli -t --escape yes Wi-Fi rows; never modifies network state."""
import re

def _split_escaped(row):
 fields=[];chars=[];escaped=False
 for ch in row:
  if escaped:
   chars.append(ch);escaped=False
  elif ch=='\\':
   escaped=True
  elif ch==':':
   fields.append(''.join(chars));chars=[]
  else:
   chars.append(ch)
 if escaped:chars.append('\\')
 fields.append(''.join(chars))
 return fields

def parse_wifi_list(raw):
 """Deduplicate BSSIDs by SSID, retaining strongest signal and active status."""
 by_name={}
 for row in raw.splitlines():
  if not row.strip():continue
  fields=_split_escaped(row)
  if len(fields)!=5:continue
  active,ssid,freq_text,signal_text,security=fields
  ssid=ssid  # SSID whitespace is significant
  if not ssid or ssid=='--':continue  # Hidden APs require manually entered SSID.
  freq=re.search(r'\d+',freq_text)
  sig=re.search(r'\d+',signal_text)
  frequency=int(freq.group()) if freq else 0
  signal=max(0,min(100,int(sig.group()))) if sig else 0
  band='2.4 GHz' if frequency and frequency<3000 else '5 GHz' if frequency<5925 else '6 GHz' if frequency else '未知'
  rowdata={'ssid':ssid,'frequency':frequency,'band':band,
           'signal':signal,'security':security or '开放','in_use':active.strip()=='*'}
  old=by_name.get(ssid)
  if old is None or rowdata['signal']>old['signal']:by_name[ssid]=rowdata
  elif rowdata['in_use']:old['in_use']=True
 return sorted(by_name.values(),key=lambda n:(not n['in_use'],-n['signal'],n['ssid']))
