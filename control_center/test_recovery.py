"""Non-destructive recovery regression tests."""
import sys,unittest
from unittest.mock import AsyncMock,patch,MagicMock
sys.path.insert(0,'control_center')
import server
class Recovery(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  patcher=patch.object(server,"remote",AsyncMock(return_value=""));patcher.start();self.addCleanup(patcher.stop)
 async def test_dead_tunnel_is_replaced(self):
  old=MagicMock(returncode=None);old.wait=AsyncMock();new=MagicMock(returncode=None)
  with patch.object(server,'HOST','192.168.128.10'),patch.object(server,'TUNNEL',old),patch.object(server,'verify',return_value=True),patch.object(server,'tunnel_healthy',AsyncMock(return_value=False)),patch.object(server.asyncio,'create_subprocess_exec',AsyncMock(return_value=new)) as spawn:
   await server.discover(None)
   old.terminate.assert_called_once();spawn.assert_awaited_once()
 async def test_healthy_tunnel_reused(self):
  old=MagicMock(returncode=None)
  with patch.object(server,'HOST','192.168.128.10'),patch.object(server,'TUNNEL',old),patch.object(server,'verify',return_value=True),patch.object(server,'tunnel_healthy',AsyncMock(return_value=True)):
   await server.discover(None);old.terminate.assert_not_called()
 async def test_pin_mismatch_never_starts_ssh(self):
  with patch.object(server,'verify',return_value=False),patch.object(server,'find',return_value='192.0.2.1'),patch.object(server.asyncio,'create_subprocess_exec',AsyncMock()) as spawn:
   with self.assertRaises(RuntimeError):await server.discover(None)
   spawn.assert_not_awaited()
if __name__=='__main__':unittest.main()

class SerialEnumeration(unittest.TestCase):
 def test_unplug_replug_changes_port(self):
  from types import SimpleNamespace
  a=SimpleNamespace(device='/dev/cu.EXAMPLE_VOICE',description='CH340',hwid='',vid=0x1a86)
  b=SimpleNamespace(device='/dev/cu.EXAMPLE_2114',description='CH340',hwid='',vid=0x1a86)
  with patch('serial.tools.list_ports.comports',side_effect=[[a],[],[b]]),patch('subprocess.run',return_value=SimpleNamespace(stdout='')):
   self.assertEqual(server.serial_ports()[0]['port'],a.device)
   self.assertEqual(server.serial_ports(),[])
   self.assertEqual(server.serial_ports()[0]['port'],b.device)

class ChannelFallback(unittest.IsolatedAsyncioTestCase):
 async def test_usb_unreachable_uses_verified_wifi(self):
  wifi='192.0.2.10'
  with patch.object(server,'HOST',None),patch.object(server,'WIFI_HOST',wifi),patch.object(server,'verify',side_effect=lambda h,*_:h==wifi),patch.object(server,'remote',AsyncMock(return_value='')),patch.object(server,'TUNNEL',None),patch.object(server.asyncio,'create_subprocess_exec',AsyncMock(return_value=MagicMock(returncode=None))):
   response=await server.discover(None)
   self.assertIn(wifi,response.text)
