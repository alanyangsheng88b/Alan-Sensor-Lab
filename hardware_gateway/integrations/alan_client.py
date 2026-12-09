"""HTTPS read-only client using an explicitly trusted CA and browser session cookie.
No password persistence, no TLS bypass. Use only a cookie issued to your authorized session.
"""
import json
import ssl
import urllib.parse
import urllib.request

class AlanClient:
    def __init__(self, endpoint, ca_file, cookie):
        u=urllib.parse.urlsplit(endpoint)
        if u.scheme!="https" or not u.hostname or u.username or u.password or u.path not in ("","/") or u.query or u.fragment:
            raise ValueError("trusted HTTPS origin required")
        if not isinstance(cookie,str) or not cookie or any(c in cookie for c in "\\r\\n"):
            raise ValueError("session cookie header required")
        self.origin=endpoint.rstrip("/")
        self.cookie=cookie
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca_file)),_NoRedirect())
    def _get(self, path):
        req=urllib.request.Request(self.origin+path,headers={"Cookie":self.cookie,"Accept":"application/json"})
        with self.opener.open(req,timeout=5) as response:
            return json.load(response)
    def snapshot(self):
        return self._get("/api/snapshot")
    def history(self,device,signal,limit=120):
        return self._get("/api/history?"+urllib.parse.urlencode(dict(device=device,signal=signal,limit=limit)))

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None
