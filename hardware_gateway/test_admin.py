import os
from pathlib import Path
import tempfile
import unittest
from admin import Store,FILES,systemctl

class AdminTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.base=Path(self.tmp.name)/"app"; self.base.mkdir()
        self.src=Path(self.tmp.name)/"src"; self.src.mkdir()
        for n in FILES: (self.src/n).write_text("initial "+n)
        self.s=Store(self.base,os.getuid()); self.a=self.s.initialize(self.src)
    def tearDown(self): self.tmp.cleanup()
    def next(self):
        (self.src/"gateway.py").write_text("next")
        return self.s.stage(self.src)
    def test_switch_and_rollback(self):
        b=self.next()
        self.s.activate(b,lambda:None,lambda:None)
        self.assertEqual(self.s.current(),b)
        self.assertEqual(self.s.state()["previous"],self.a)
        self.s.activate(self.a,lambda:None,lambda:None)
        self.assertEqual(self.s.current(),self.a)
    def test_health_failure(self):
        b=self.next(); calls=[]
        def check():
            calls.append(1)
            if len(calls)==1: raise ValueError("fixture")
        with self.assertRaises(ValueError): self.s.activate(b,lambda:None,check)
        self.assertEqual(self.s.current(),self.a)
        self.assertIsNone(self.s.state()["pending"])
    def test_reboot_recovers_pending(self):
        b=self.next(); state=self.s.state()
        state["pending"]={"old":self.a,"candidate":b}
        self.s.save(state); self.s.point(b)
        self.s.recover()
        self.assertEqual(self.s.current(),self.a)
        self.assertIsNone(self.s.state()["pending"])
    def test_umask_077_still_allows_service_read(self):
        old=os.umask(0o077)
        try:
            b=self.next()
            self.assertEqual(self.s.releases.stat().st_mode & 0o777,0o755)
            self.assertEqual((self.s.releases/b).stat().st_mode & 0o777,0o755)
            self.assertEqual((self.s.releases/b/"gateway.py").stat().st_mode & 0o777,0o644)
        finally: os.umask(old)
    def test_recover_with_corrupt_candidate(self):
        b=self.next(); state=self.s.state()
        state["pending"]={"old":self.a,"candidate":b}
        self.s.save(state); self.s.point(b)
        (self.s.releases/b/"gateway.py").write_text("corrupt")
        self.s.recover()
        self.assertEqual(self.s.current(),self.a)
    def test_reject_tamper_symlink_and_arbitrary_service(self):
        b=self.next(); (self.s.releases/b/"gateway.py").write_text("changed")
        with self.assertRaises(ValueError): self.s.verify(b)
        (self.src/"gateway.py").unlink(); (self.src/"gateway.py").symlink_to("/etc/passwd")
        with self.assertRaises(ValueError): self.s.stage(self.src)
        with self.assertRaises(ValueError): systemctl("restart","ssh.service")
        with self.assertRaises(ValueError): self.s.verify("../../etc")
