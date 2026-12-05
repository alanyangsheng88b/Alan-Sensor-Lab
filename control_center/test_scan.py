"""Read-only tests for names containing spaces, Unicode and nmcli separators."""
import unittest
from wifi_scan import parse_wifi_list

class TestScan(unittest.TestCase):
 def test_hotspots_and_spaces(self):
  rows=('*:Example-5G:2437 MHz:88:WPA2\n'
        ':Example iPhone:2412 MHz:70:WPA2\n'
        ':Example iPhone:2412 MHz:35:WPA2\n'
        ':Example\\:Phone:5180 MHz:42:WPA2 WPA3\n'
        ':中文 热点:2462 MHz:75:WPA2\n'
        ':--:2462 MHz:20:--\n')
  result=parse_wifi_list(rows)
  self.assertEqual([n['ssid'] for n in result],['Example-5G','中文 热点','Example iPhone','Example:Phone'])
  self.assertEqual(result[2]['signal'],70)
  self.assertTrue(result[0]['in_use'])
  self.assertEqual(result[3]['band'],'5 GHz')
 def test_empty_and_malformed(self):
  self.assertEqual(parse_wifi_list(':--:0:0:--\ninvalid\n'),[])
