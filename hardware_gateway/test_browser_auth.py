import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from gateway import BrowserAuth, Gateway, secret_digest, COOKIE

class AuthTests(unittest.TestCase):
    def test_pair_once_and_limit(self):
        a=BrowserAuth()
        code=a.new_pair()
        self.assertTrue(a.redeem(code))
        self.assertFalse(a.redeem(code))
        code=a.new_pair()
        wrong="00000000" if code!="00000000" else "00000001"
        for _ in range(5): self.assertFalse(a.redeem(wrong))
        self.assertFalse(a.redeem(code))
    def test_session_persistence_and_revoke(self):
        with tempfile.TemporaryDirectory() as t:
            path=str(Path(t)/"db")
            a=BrowserAuth(secret_digest("admin"),path)
            raw,_=a.issue(True)
            sid=a.session(raw)
            self.assertTrue(a.elevate(sid,"admin"))
            a.set_guest(False)
            a.db.close()
            b=BrowserAuth(secret_digest("admin"),path)
            self.assertEqual(b.session(raw),sid)
            self.assertFalse(b.is_admin(sid))
            self.assertFalse(b.guest_enabled())
            b.revoke(sid)
            self.assertIsNone(b.session(raw))
            b.db.close()
    def test_expiry(self):
        a=BrowserAuth(secret_digest("admin"))
        raw,_=a.issue(False)
        sid=a.session(raw)
        self.assertTrue(a.elevate(sid,"admin"))
        with patch("gateway.time.monotonic",return_value=10**12):
            self.assertFalse(a.is_admin(sid))
            code=a.new_pair()
        with patch("gateway.time.monotonic",return_value=10**12+181):
            self.assertFalse(a.redeem(code))
        with patch("gateway.time.time",return_value=10**12):
            self.assertIsNone(a.session(raw))

class APITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        with patch("gateway.browser_auth",return_value=BrowserAuth(secret_digest("separate-admin"))):
            self.g=Gateway({"mqtt_password":"test","web_token":"x"*40})
        app=web.Application()
        app.router.add_get("/api/{action}",self.g.api)
        app.router.add_post("/api/{action}",self.g.api)
        app.router.add_get("/ws",self.g.ws)
        self.client=TestClient(TestServer(app))
        await self.client.start_server()
        self.origin="https://"+self.client.make_url("/").host+":"+str(self.client.make_url("/").port)
    async def asyncTearDown(self):
        await self.client.close()
        self.g.auth.db.close()
    async def post(self,action,data,cookie=None,origin=None):
        headers={"Origin":origin or self.origin}
        if cookie: headers["Cookie"]=COOKIE+"="+cookie
        return await self.client.post("/api/"+action,json=data,headers=headers)
    async def test_roles_csrf_pair_and_revocation(self):
        r=await self.client.get("/api/status")
        self.assertEqual(set((await r.json()).keys()),{"role","guest_enabled","gateway_online","broker_online","admin_configured","persistent"})
        self.assertEqual((await self.post("create-pair",{})).status,401)
        self.assertEqual((await self.post("login",{"token":"x"*40},origin="https://evil.example")).status,403)
        r=await self.post("login",{"token":"x"*40,"remember":True})
        self.assertEqual(r.status,200)
        c=r.cookies[COOKIE]
        self.assertTrue(c["secure"] and c["httponly"])
        self.assertEqual(c["samesite"],"Strict")
        self.assertEqual(c["max-age"],"604800")
        raw=c.value
        self.assertEqual((await self.post("create-pair",{},raw)).status,403)
        self.assertEqual((await self.post("admin",{"secret":"x"*40},raw)).status,403)
        self.assertEqual((await self.post("admin",{"secret":"separate-admin"},raw)).status,200)
        r=await self.post("create-pair",{},raw);code=(await r.json())["code"]
        r=await self.post("pair",{"code":code});other=r.cookies[COOKIE].value
        self.assertEqual((await self.post("pair",{"code":code})).status,403)
        self.assertEqual((await self.post("guest-setting",{"enabled":False},other)).status,403)
        self.assertEqual((await self.post("guest-setting",{"enabled":False},raw)).status,200)
        self.assertEqual((await self.post("revoke-others",{},raw)).status,200)
        self.assertIsNone(self.g.auth.session(other))
        self.assertEqual((await self.post("logout",{},raw)).status,200)
        self.assertIsNone(self.g.auth.session(raw))
    async def test_ws_cookie_and_legacy(self):
        r=await self.post("login",{"token":"x"*40})
        raw=r.cookies[COOKIE].value
        ws=await self.client.ws_connect("/ws",headers={"Origin":self.origin,"Cookie":COOKIE+"="+raw})
        await ws.send_str("session")
        self.assertEqual((await ws.receive_json())["type"],"ready")
        self.assertEqual((await ws.receive_json())["type"],"snapshot")
        await self.post("logout",{},raw)
        await ws.send_json({"type":"command","device":"test","signal":"x","value":1})
        from aiohttp import WSMsgType
        self.assertIn((await ws.receive()).type,(WSMsgType.CLOSE,WSMsgType.CLOSED))
        await ws.close()
        ws=await self.client.ws_connect("/ws",headers={"Origin":self.origin})
        await ws.send_str("x"*40)
        self.assertEqual((await ws.receive_json())["type"],"ready")
        await ws.close()
