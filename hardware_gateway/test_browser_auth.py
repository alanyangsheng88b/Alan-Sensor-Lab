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
    async def test_hybrid_permissions(self):
        self.g.bus.ingest("esp","heartbeat",1,"mqtt")
        self.assertEqual((await self.client.get("/api/hybrid")).status,401)
        overview=await (await self.client.get("/api/overview")).json()
        self.assertNotIn("hybrid",overview)
        login=await self.post("login",{"token":"x"*40})
        headers={"Cookie":COOKIE+"="+login.cookies[COOKIE].value}
        result=await self.client.get("/api/hybrid",headers=headers)
        self.assertEqual(result.status,200)
        self.assertEqual((await result.json())["schema"],"alan.device-model/v1")
        self.assertEqual((await self.post("hybrid",{},login.cookies[COOKIE].value)).status,403)
    async def test_v25_rest_permissions(self):
        self.g.bus.ingest("rdk-x5","hands",2,"rdk")
        for path in ("/api/snapshot","/api/history?device=rdk-x5&signal=hands"):
            self.assertEqual((await self.client.get(path)).status,401)
        r=await self.post("login",{"token":"x"*40})
        raw=r.cookies[COOKIE].value
        headers={"Cookie":COOKIE+"="+raw}
        r=await self.client.get("/api/history?device=rdk-x5&signal=hands",headers=headers)
        self.assertEqual(r.status,200)
        self.assertEqual((await r.json())["samples"][0]["value"],2)
        self.assertEqual((await self.client.get("/api/snapshot",headers=headers)).status,200)
        self.assertEqual((await self.client.get("/api/history?device=rdk-x5&signal=hands&limit=999",headers=headers)).status,400)
        self.assertEqual((await self.post("runtime-mappings",{"rules":[]},raw)).status,403)
        r=await self.post("admin-login",{"secret":"separate-admin"})
        admin=r.cookies[COOKIE].value
        self.assertEqual((await self.post("runtime-mappings",{"rules":[]},admin,origin="https://evil.example")).status,403)
        self.assertEqual((await self.post("runtime-mappings",{"rules":[]},admin)).status,200)
        self.assertEqual((await self.post("runtime-mappings",{"rules":[{}]},admin)).status,400)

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

    async def test_guest_projection_and_direct_admin(self):
        self.g.host={"sampled_at":__import__("time").time(),"memory":{"MemTotal":1024,"MemAvailable":512,"secret":"PRIVATE"},"disk":{"total":100,"free":20},"uptime_s":10,"thermal":[],"interfaces":[{"name":"PRIVATE"}],"kernel":"PRIVATE"}
        self.g.bus.ingest("private-device","private-signal",1,"mqtt")
        r=await self.client.get("/api/overview");data=await r.json()
        self.assertEqual(r.status,200)
        self.assertEqual(data["online_count"],1)
        self.assertEqual(data["host"]["memory"]["MemAvailable"],512)
        self.assertNotIn("PRIVATE",str(data))
        self.assertNotIn("private-device",str(data))
        self.assertNotIn("commands",data)
        self.assertEqual((await self.post("admin-login",{"secret":"x"*40})).status,403)
        r=await self.post("admin-login",{"secret":"separate-admin","remember":True})
        self.assertEqual(r.status,200)
        raw=r.cookies[COOKIE].value
        self.assertTrue(self.g.auth.is_admin(self.g.auth.session(raw)))
        self.assertEqual((await self.post("guest-setting",{"enabled":False},raw)).status,200)
        self.assertEqual((await self.client.get("/api/overview")).status,403)
        self.assertEqual((await self.post("lock",{},raw)).status,200)
        self.assertEqual((await self.post("guest-setting",{"enabled":True},raw)).status,403)

class DirectAdminPersistence(unittest.TestCase):
    def test_migration_and_remembered_admin(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            p=str(Path(tmp)/"db")
            db=sqlite3.connect(p)
            db.execute("CREATE TABLE sessions (sid TEXT PRIMARY KEY, expires REAL NOT NULL)")
            db.commit();db.close()
            a=BrowserAuth(secret_digest("admin"),p)
            raw,_=a.issue(True,role="admin")
            a.db.close()
            b=BrowserAuth(secret_digest("admin"),p)
            sid=b.session(raw)
            self.assertTrue(b.is_admin(sid))
            self.assertEqual([row[1] for row in b.db.execute("PRAGMA table_info(sessions)")],["sid","expires"])
            b.db.execute("INSERT INTO sessions VALUES (?,?)",("old-version-session",10**12))
            b.db.commit()
            c=BrowserAuth(secret_digest("new-admin"),p)
            self.assertFalse(c.is_admin(c.session(raw)))
            c.db.close()
            b.lock(sid)
            self.assertFalse(b.is_admin(sid))
            b.db.close()

class PasswordTests(unittest.TestCase):
    def test_change_password_persistence_anchor_and_revocation(self):
        from gateway import password_verifier, verify_admin_password
        with tempfile.TemporaryDirectory() as tmp:
            path=str(Path(tmp)/"db")
            anchor=password_verifier("temporary-test")
            self.assertTrue(verify_admin_password("temporary-test",anchor))
            self.assertFalse(verify_admin_password("wrong",anchor))
            a=BrowserAuth(anchor,path)
            raw,_=a.issue(True,role="admin")
            sid=a.session(raw)
            other,_=a.issue(True)
            code=a.new_pair()
            self.assertFalse(a.change_password(sid,"wrong","Strong-new-2026"))
            self.assertFalse(a.change_password(sid,"temporary-test","aaaaaaaaaaaa"))
            self.assertTrue(a.change_password(sid,"temporary-test","Strong-new-2026"))
            self.assertIsNone(a.session(raw))
            self.assertIsNone(a.session(other))
            self.assertFalse(a.redeem(code))
            self.assertFalse(a.check_admin_secret("temporary-test"))
            a.db.close()
            b=BrowserAuth(anchor,path)
            self.assertTrue(b.check_admin_secret("Strong-new-2026"))
            self.assertFalse(b.check_admin_secret("temporary-test"))
            self.assertEqual([x[1] for x in b.db.execute("PRAGMA table_info(sessions)")],["sid","expires"])
            b.db.close()
            c=BrowserAuth(password_verifier("local-reset-test"),path)
            self.assertTrue(c.check_admin_secret("local-reset-test"))
            self.assertFalse(c.check_admin_secret("Strong-new-2026"))
            c.db.close()
    def test_memory_only_cannot_change(self):
        a=BrowserAuth(secret_digest("old-admin"))
        raw,_=a.issue(True,role="admin")
        self.assertFalse(a.change_password(a.session(raw),"old-admin","Strong-new-2026"))
        a.db.close()

class PasswordAPI(APITests):
    async def test_change_requires_admin_and_current_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.g.auth.db.close()
            self.g.auth=BrowserAuth(secret_digest("old-admin"),str(Path(tmp)/"db"))
            r=await self.post("login",{"token":"x"*40})
            operator=r.cookies[COOKIE].value
            self.assertEqual((await self.post("change-password",{"current":"old-admin","new":"Strong-new-2026"},operator)).status,403)
            r=await self.post("admin-login",{"secret":"old-admin","remember":True})
            raw=r.cookies[COOKIE].value
            self.assertEqual((await self.post("change-password",{"current":"bad","new":"Strong-new-2026"},raw)).status,403)
            r=await self.post("change-password",{"current":"old-admin","new":"Strong-new-2026"},raw)
            self.assertEqual(r.status,200)
            self.assertEqual(r.cookies[COOKIE]["max-age"],"0")
            self.assertIsNone(self.g.auth.session(raw))
            self.assertIsNone(self.g.auth.session(operator))
            self.assertEqual((await self.post("admin-login",{"secret":"old-admin"})).status,403)
            self.assertEqual((await self.post("admin-login",{"secret":"Strong-new-2026"})).status,200)

class DurationTests(unittest.TestCase):
    def test_modes_and_renewal(self):
        from gateway import LONG_SESSION_TTL
        with tempfile.TemporaryDirectory() as tmp:
            path=str(Path(tmp)/"db")
            a=BrowserAuth(secret_digest("Strong-admin-2026"),path)
            with patch("gateway.time.time",return_value=1000000):
                short,ttl=a.issue("session");self.assertEqual(ttl,28800)
                week,ttl=a.issue("week");self.assertEqual(ttl,604800)
                long,ttl=a.issue("long",role="admin");self.assertEqual(ttl,LONG_SESSION_TTL)
                sid=a.session(long);self.assertFalse(a.renew_long(sid))
            a.db.close()
            b=BrowserAuth(secret_digest("Strong-admin-2026"),path)
            with patch("gateway.time.time",return_value=1000000+10*86400):
                self.assertIsNone(b.session(short));self.assertIsNone(b.session(week))
                self.assertTrue(b.is_admin(b.session(long)))
                self.assertTrue(b.renew_long(sid));self.assertFalse(b.renew_long(sid))
            with patch("gateway.time.time",return_value=1000000+LONG_SESSION_TTL+86400):
                self.assertEqual(b.session(long),sid)
                b.revoke(sid);self.assertFalse(b.renew_long(sid));self.assertIsNone(b.session(long))
            b.db.close()
    def test_no_long_without_persistence(self):
        a=BrowserAuth()
        with self.assertRaises(ValueError):a.issue("long")
        a.db.close()

class DurationAPI(APITests):
    async def test_duration_cookies_and_guards(self):
        from gateway import LONG_SESSION_TTL
        with tempfile.TemporaryDirectory() as tmp:
            self.g.auth.db.close()
            self.g.auth=BrowserAuth(secret_digest("Strong-admin-2026"),str(Path(tmp)/"db"))
            self.assertEqual((await self.post("login",{"token":"x"*40,"duration":"invalid"})).status,400)
            r=await self.post("login",{"token":"x"*40,"duration":"session"})
            self.assertEqual(r.cookies[COOKIE]["max-age"],"")
            r=await self.post("login",{"token":"x"*40,"duration":"week"})
            self.assertEqual(r.cookies[COOKIE]["max-age"],"604800")
            r=await self.post("admin-login",{"secret":"Strong-admin-2026","duration":"long"})
            self.assertEqual(r.status,200)
            c=r.cookies[COOKIE];self.assertEqual(c["max-age"],str(LONG_SESSION_TTL))
            sid=self.g.auth.session(c.value)
            self.g.auth.db.execute("UPDATE sessions SET expires=expires-172800 WHERE sid=?",(sid,))
            self.g.auth.db.commit()
            r=await self.client.get("/api/status",headers={"Cookie":COOKIE+"="+c.value})
            self.assertEqual(r.cookies[COOKIE]["max-age"],str(LONG_SESSION_TTL))
            self.g.auth.admin_hash=secret_digest("000000000000")
            r=await self.post("admin-login",{"secret":"000000000000","duration":"long"})
            self.assertEqual(r.status,200)
            data=await r.json()
            self.assertEqual(data["duration"],"session")
            self.assertTrue(data["notice"])
            self.assertEqual(r.cookies[COOKIE]["max-age"],"")
            self.assertTrue(self.g.auth.is_admin(self.g.auth.session(r.cookies[COOKIE].value)))
            r=await self.post("admin-login",{"secret":"incorrect","duration":"session"})
            self.assertEqual(r.status,403)
            self.assertEqual((await r.json())["code"],"invalid_credentials")
            self.g.auth.admin_hash=""
            r=await self.post("admin-login",{"secret":"anything","duration":"session"})
            self.assertEqual(r.status,403)
            self.assertEqual((await r.json())["code"],"admin_not_configured")

    async def test_memory_only_long_fallback(self):
        r=await self.post("admin-login",{"secret":"separate-admin","duration":"long"})
        self.assertEqual(r.status,200)
        data=await r.json()
        self.assertEqual(data["duration"],"session")
        self.assertTrue(data["notice"])
        self.assertEqual(r.cookies[COOKIE]["max-age"],"")

class VisionPreviewPermissions(APITests):
    async def test_preview_guard_and_no_store(self):
        from unittest.mock import AsyncMock
        p="/api/vision-preview?mode=raw"
        self.assertEqual((await self.client.get(p)).status,401)
        op=await self.post("login",{"token":"x"*40})
        headers={"Cookie":COOKIE+"="+op.cookies[COOKIE].value}
        self.assertEqual((await self.client.get(p,headers=headers)).status,403)
        admin=await self.post("admin-login",{"secret":"separate-admin"})
        headers={"Cookie":COOKIE+"="+admin.cookies[COOKIE].value}
        self.assertEqual((await self.client.get("/api/vision-preview?mode=http://example.com",headers=headers)).status,400)
        with patch.object(self.g,"preview_jpeg",new=AsyncMock(return_value=b"\xff\xd8\xff\xd9")) as fetch:
            r=await self.client.get(p,headers=headers)
            self.assertEqual(r.status,200)
            self.assertEqual(await r.read(),b"\xff\xd8\xff\xd9")
            self.assertIn("no-store",r.headers["Cache-Control"])
            fetch.assert_awaited_once_with("raw")
            self.assertEqual((await self.client.get(p,headers=headers)).status,429)
