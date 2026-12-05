"""USB-to-Wi-Fi readiness derived from measured authentication and video checks."""
import time,ipaddress
def describe(host,mac_networks,check):
 fresh=time.time()-check.get('checked',0)<30
 ready=fresh and check.get('host')==host and all(check.get(k) for k in ('reachable','fingerprint','authenticated','video'))
 same=False
 for ip,mask in mac_networks:
  try:
   prefix=bin(int(mask,16)).count('1');same=same or ipaddress.ip_address(host) in ipaddress.ip_network(ip+'/'+str(prefix),strict=False)
  except (ValueError,TypeError):pass
 if ready:message='无线SSH和原视频接口已独立验证，现在可以拔掉USB-C；网页将自动接续。'
 elif not host:message='先用USB-C连接RDK并完成Wi-Fi配网。'
 elif not fresh:message='保持USB-C连接，点击“验证无线连接”，通过后再拔线。'
 elif not check.get('reachable') and not same:message='Mac与RDK的IP不在同一子网，且无线SSH实测不可达。先让Mac加入RDK所在Wi-Fi，再验证；请保留USB-C。'
 else:message=check.get('error') or '无线SSH或视频未验证通过，请保留USB-C并重新检查。'
 return {'ready':ready,'host':host,'message':message,'checked':check.get('checked'),'same_subnet':same}
