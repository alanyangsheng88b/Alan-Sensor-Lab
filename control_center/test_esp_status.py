import unittest
from esp_status import summarize
class ESP(unittest.TestCase):
 def test_discovery_is_not_authenticated_link(self):
  self.assertFalse(summarize({'discovered':True},{},True)['link_online'])
 def test_offline_rdk_cannot_reuse_old_ack(self):
  d=summarize({'discovered':True},{'esp_online':True,'ack_age_s':.1,'last_ack_seq':7},False)
  self.assertFalse(d['link_online']);self.assertIsNone(d['last_ack_seq'])
 def test_fresh_ack_distinct_from_screen_verification(self):
  d=summarize({'screen_verified':False},{'esp_online':True,'ack_age_s':.2},True)
  self.assertTrue(d['link_online']);self.assertFalse(d['screen_verified'])
 def test_authenticated_peer_address_overrides_discovery_hint(self):
  d=summarize({'ip':'192.0.2.9'},{'esp_online':True,'ack_age_s':.2,'esp_host':'172.20.10.5'},True)
  self.assertEqual(d['ip'],'172.20.10.5');self.assertEqual(d['ip_source'],'RDK认证ACK')
 def test_expired_ack_rejected(self):
  self.assertFalse(summarize({}, {'esp_online':True,'ack_age_s':5},True)['link_online'])

class SenderRates(unittest.TestCase):
 def test_stale_sender_never_reports_rate(self):
  import server
  from unittest.mock import patch
  with patch.object(server,'ESP_RATE_SAMPLE',('s',10,20,1)):
   self.assertIsNone(server.esp_rates({'link_online':True,'sender_age_s':30,'sender':{'source_frames':12,'packets':24}},{'session':'s'})['source_hz'])
 def test_counter_reset_never_reports_negative_rate(self):
  import server
  from unittest.mock import patch
  with patch.object(server,'ESP_RATE_SAMPLE',('s',100,200,1)),patch.object(server.time,'monotonic',return_value=3):
   d=server.esp_rates({'link_online':True,'sender_age_s':0,'sender':{'source_frames':2,'packets':4}},{'session':'s'})
   self.assertIsNone(d['packet_hz'])
 def test_concurrent_reads_preserve_measured_rate(self):
  import server
  from unittest.mock import patch
  def sample(frames,packets,stamp):return {'link_online':True,'sender_age_s':0,'sender_sampled':stamp,'sender':{'source_frames':frames,'packets':packets}}
  with patch.object(server,'ESP_RATE_SAMPLE',None),patch.object(server,'ESP_RATE_LAST',{'source_hz':None,'packet_hz':None}):
   server.esp_rates(sample(10,20,1),{'session':'s'})
   a=server.esp_rates(sample(23,46,3),{'session':'s'})
   b=server.esp_rates(sample(23,46,3),{'session':'s'})
   self.assertEqual(a['source_hz'],6.5);self.assertEqual(a,b)

class PoseReadiness(unittest.TestCase):
 def test_people_detection_cannot_pass_as_pose(self):
  from esp_status import pose_readiness
  services='Id=digua-yolo.service\nActiveState=active\n\nId=digua-pose-v46.service\nActiveState=inactive'
  self.assertFalse(pose_readiness({'model':'yolov5'},services,0)['ready'])
 def test_requires_both_services_and_fresh_sender(self):
  from esp_status import pose_readiness
  services='Id=digua-yolo.service\nActiveState=active\n\nId=digua-pose-v46.service\nActiveState=active'
  self.assertTrue(pose_readiness({'model':'tros-body'},services,.2)['ready'])
  self.assertFalse(pose_readiness({'model':'tros-body'},services,100)['ready'])
