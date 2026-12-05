import threading
import unittest
from unittest.mock import patch
from pose_stream import PoseStream


class StreamIsolation(unittest.TestCase):
    def test_shadow_never_opens_pose_socket(self):
        stop=threading.Event()
        with patch('pose_stream.Source') as source,patch('pose_stream.socket.socket') as sock:
            source.return_value.sample.side_effect=lambda:(stop.set() or {'wireless':{}},None,{})
            stream=PoseStream(b'x'*32,stop);stream.start();stream.join(2)
            self.assertFalse(stream.is_alive());sock.assert_not_called()
            self.assertEqual(stream.report()['packets'],0)
            self.assertFalse(stream.report()['wire_transmission_enabled'])

    def test_source_failure_isolated_from_caller(self):
        stop=threading.Event()
        def fail():stop.set();raise ValueError('bad source')
        with patch('pose_stream.Source') as source:
            source.return_value.sample.side_effect=fail
            stream=PoseStream(b'x'*32,stop);stream.start();stream.join(2)
            self.assertEqual(stream.report()['errors'],{'ValueError':1})

    def test_rate_is_bounded(self):
        for hz in (0,9,100):
            with self.assertRaises(ValueError):PoseStream(b'x'*32,threading.Event(),hz=hz)


if __name__=='__main__':unittest.main()
