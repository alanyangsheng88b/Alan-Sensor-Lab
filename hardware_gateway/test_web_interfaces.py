import unittest
from unittest.mock import patch, AsyncMock
from gateway import desired_web_addresses, refresh_web_sites

class AddressTests(unittest.TestCase):
    def test_legacy(self):
        self.assertEqual(desired_web_addresses({"web_bind":"172.20.10.4"}),{"172.20.10.4"})
    def test_follow(self):
        cfg={"web_bind":"172.20.10.4","web_interfaces":["wlan0","ap0"]}
        self.assertEqual(desired_web_addresses(cfg,{"wlan0":"172.20.10.7","ap0":"192.168.4.1"}.get),{"172.20.10.7","192.168.4.1"})
        self.assertEqual(desired_web_addresses(cfg,{"wlan0":None,"ap0":"192.168.4.1"}.get),{"192.168.4.1"})
        self.assertEqual(desired_web_addresses(cfg,{"wlan0":"8.8.8.8","ap0":"127.0.0.1"}.get),set())
    def test_reject_other_interfaces(self):
        for v in (["eth0"],["wlan0","wlan0"],"wlan0",[{}],["wlan0","ap0","eth0"]):
            with self.assertRaises(ValueError): desired_web_addresses({"web_interfaces":v})
class SiteTests(unittest.IsolatedAsyncioTestCase):
    async def test_rebind(self):
        cfg={"web_interfaces":["wlan0","ap0"]}
        sites={}
        first,second,third=AsyncMock(),AsyncMock(),AsyncMock()
        with patch("gateway.web.TCPSite",side_effect=[first,second,third]):
            await refresh_web_sites(None,None,cfg,sites,{"wlan0":"172.20.10.4","ap0":"192.168.4.1"}.get)
            await refresh_web_sites(None,None,cfg,sites,{"wlan0":"172.20.10.7","ap0":"192.168.4.1"}.get)
        self.assertEqual(set(sites),{"172.20.10.7","192.168.4.1"})
        first.stop.assert_awaited_once()
        second.stop.assert_not_awaited()
        third.start.assert_awaited_once()
    async def test_bind_failure_retried(self):
        cfg={"web_interfaces":["wlan0"]}; sites={}
        bad,good=AsyncMock(),AsyncMock();bad.start.side_effect=OSError("bind")
        with patch("gateway.web.TCPSite",side_effect=[bad,good]):
            await refresh_web_sites(None,None,cfg,sites,lambda _:"172.20.10.4")
            self.assertFalse(sites)
            await refresh_web_sites(None,None,cfg,sites,lambda _:"172.20.10.4")
        self.assertIn("172.20.10.4",sites)
