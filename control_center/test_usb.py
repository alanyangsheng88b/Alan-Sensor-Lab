import unittest
from types import SimpleNamespace
from unittest.mock import patch
from usb_link import ensure_usb
class USB(unittest.TestCase):
 def test_renumbered_interface_only_its_service_configured(self):
  def run(args,**kwargs):
   if '-listallhardwareports' in args:out='Hardware Port: sunrise5\nDevice: en12\n'
   elif '-listnetworkserviceorder' in args:out='(1) Wi-Fi\n(Hardware Port: Wi-Fi, Device: en0)\n\n(2) RDK Cable\n(Hardware Port: sunrise5, Device: en12)\n'
   elif '-getinfo' in args:out='DHCP Configuration'
   else:out=''
   return SimpleNamespace(returncode=0,stdout=out)
  with patch('usb_link.subprocess.run',side_effect=run) as mock:
   self.assertEqual(ensure_usb()['interface'],'en12')
   writes=[c.args[0] for c in mock.call_args_list if '-setmanual' in c.args[0]]
   self.assertEqual(writes,[['networksetup','-setmanual','RDK Cable','192.168.128.11','255.255.255.0','']])
 def test_absent_adapter_never_changes_network(self):
  with patch('usb_link.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout='Hardware Port: Wi-Fi\nDevice: en0')) as mock:
   self.assertFalse(ensure_usb()['present']);self.assertEqual(mock.call_count,1)
