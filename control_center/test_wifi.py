"""Fault-injection checks of RDK transaction logic without hardware mutations."""
import importlib.util,sys,types,unittest
from unittest.mock import MagicMock,patch
class WifiTests(unittest.TestCase):
 def setUp(self):
  fake=types.SimpleNamespace(SystemBus=MagicMock(),Interface=MagicMock(),UInt32=int,ByteArray=bytes,ObjectPath=str)
  with patch.dict(sys.modules,dbus=fake):
   spec=importlib.util.spec_from_file_location('wifi','control_center/rdk_wifi.py');self.m=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.m)
  self.m.NM=MagicMock();self.m.NM.CheckpointCreate.return_value='/org/freedesktop/NetworkManager/Checkpoint/1'
  self.m.props=MagicMock(side_effect=[{'ActiveConnection':'/active'},{'Uuid':'old'}])
 def test_prepare_does_not_activate(self):
  d=self.m.execute({'action':'prepare','ssid':'测试WiFi','password':'example123'})
  self.assertEqual(d['previous_uuid'],'old');self.m.NM.ActivateConnection.assert_not_called();self.m.NM.CheckpointCreate.assert_called_once_with([self.m.NM.GetDeviceByIpIface.return_value],90,2)
 def test_profile_failure_rolls_back(self):
  self.m.dbus.Interface.return_value.AddConnectionUnsaved.side_effect=RuntimeError('failure')
  with self.assertRaises(RuntimeError):self.m.execute({'action':'prepare','ssid':'wifi','password':'example123'})
  self.m.NM.CheckpointRollback.assert_called_once()
 def test_wrong_network_cannot_keep(self):
  self.m.props.side_effect=[{'ActiveConnection':'/active'},{'Uuid':'wrong'}]
  with self.assertRaises(ValueError):self.m.execute({'action':'keep','checkpoint':'/org/freedesktop/NetworkManager/Checkpoint/1','uuid':'new'})
  self.m.NM.CheckpointDestroy.assert_not_called()
 def test_no_old_network_rejected(self):
  self.m.props.side_effect=[{'ActiveConnection':'/'}]
  with self.assertRaises(ValueError):self.m.execute({'action':'prepare','ssid':'wifi','password':'x'})
  self.m.NM.CheckpointCreate.assert_not_called()
 def test_usb_allows_disconnected_wifi_prepare(self):
  self.m.props.side_effect=[{'ActiveConnection':'/'}]
  d=self.m.execute({'action':'prepare','ssid':'new wifi','password':'example123','allow_offline':True})
  self.assertEqual(d['previous_uuid'],'');self.m.NM.ActivateConnection.assert_not_called()
if __name__=='__main__':unittest.main()
