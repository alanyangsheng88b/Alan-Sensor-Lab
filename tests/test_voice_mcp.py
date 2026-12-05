import copy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from urllib.error import URLError

MODULE = Path(__file__).resolve().parents[1] / 'voice/mcp_server.py'
spec = importlib.util.spec_from_file_location('voice_mcp', MODULE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def status(frame=1, stamp=99.9, model='yolov5', names=('person', 'person')):
    return {'frames': frame, 'published_unix': stamp, 'model': model, 'requested_model': model,
            'error': None, 'model_error': '', 'detections': [{'name': n} for n in names]}


def interaction(frame=10, stamp=99.9, count=2):
    return {'model': 'tros-body', 'active': True, 'stale': False, 'updated_at': stamp,
            'source_frame': frame, 'server_instance': 'test-rdk', 'count': count,
            'people': [{'session_id': i+1, 'missing_seconds': 0} for i in range(count)],
            'hands': [{}, {}, {}], 'persons': [{'type': 'head'}, {'type': 'hand'}]}


class Samples:
    def __init__(self, first=None, second=None, interactions=None):
        self.now = 100.
        self.statuses = [first if first is not None else status(),
                         second if second is not None else status(2, 100.4)]
        self.interactions = interactions or []
        self.paths = []

    def fetch(self, path):
        self.paths.append(path)
        return copy.deepcopy((self.statuses if path == '/status' else self.interactions).pop(0))

    def sleep(self, seconds):
        self.now += seconds

    def reader(self):
        return m.PeopleReader(fetch=self.fetch, clock=lambda: self.now, sleep=self.sleep)


class PeopleTests(unittest.TestCase):
    def test_two_people_excludes_heads_and_hands(self):
        s = Samples(second=status(2, 100.4, names=('person', 'head', 'hand', 'face', 'person')))
        data = s.reader().read()
        self.assertEqual(data['count'], 2)
        self.assertEqual(data['source_frame'], 2)
        self.assertEqual(data['source_published_unix'], 100.4)
        self.assertEqual(s.paths, ['/status', '/status'])
        self.assertFalse(data['speech_verified'])
        self.assertFalse(data['screen']['online'])

    def test_real_zero_is_not_error(self):
        data = Samples(status(names=()), status(2, 100.4, names=())).reader().read()
        self.assertEqual(data['count'], 0)

    def test_frame_stall_never_returns_cached_count(self):
        with self.assertRaisesRegex(m.SourceError, '帧未前进'):
            Samples(second=status(1, 100.4)).reader().read()

    def test_old_and_future_timestamp(self):
        for stamp in (90, 101, float('nan')):
            with self.subTest(stamp=stamp), self.assertRaises(m.SourceError):
                Samples(first=status(stamp=stamp)).reader().read()

    def test_stamp_not_advanced_even_with_frames(self):
        with self.assertRaises(m.SourceError):
            Samples(second=status(2, 99.9)).reader().read()

    def test_model_switch_or_error_or_missing_data(self):
        cases = [dict(status(), error='camera failed'), dict(status(), model_error='BPU failed'),
                 dict(status(), requested_model='tros-body'), dict(status(), model=[]),
                 dict(status(), frames=True), dict(status(), detections=None),
                 dict(status(), detections=[{'class': 'person'}])]
        for first in cases:
            with self.subTest(first=first), self.assertRaises(m.SourceError):
                Samples(first=first).reader().read()
        with self.assertRaises(m.SourceError):
            Samples(second=status(2, 100.4, 'yolov8')).reader().read()

    def test_screen_ack_must_be_fresh_and_match(self):
        s = status(2, 100.4)
        w = {'esp_online': True, 'status': 'RUNNING', 'error': None, 'ack_age_s': .2,
             'last_ack_unix': 100.3, 'last_ack_seq': 9, 'rdk_frame': 2, 'people': 2, 'model': 'yolov5'}
        s['wireless'] = w
        data = Samples(second=s).reader().read()
        self.assertTrue(data['screen']['matches_current_count_and_model'])
        for change in ({'ack_age_s': 3}, {'last_ack_unix': 95}, {'rdk_frame': 3}, {'error': 'offline'}):
            s['wireless'] = dict(w, **change)
            self.assertFalse(Samples(second=s).reader().read()['screen']['online'])
        for change in ({'people': 1}, {'model': 'tros-body'}):
            s['wireless'] = dict(w, **change)
            screen = Samples(second=s).reader().read()['screen']
            self.assertTrue(screen['online'])
            self.assertFalse(screen['matches_current_count_and_model'])

    def tros(self, first=None, second=None):
        return Samples(status(model='tros-body'), status(2, 100.4, 'tros-body'),
                       [first if first is not None else interaction(),
                        second if second is not None else interaction(11, 100.4)])

    def test_tros_counts_sessions_not_heads_or_hands(self):
        data = self.tros().reader().read()
        self.assertEqual(data['count'], 2)
        self.assertEqual(data['tros_source_frame'], 11)
        self.assertEqual(data['tros_updated_at'], 100.4)

    def test_real_tros_schema_string_frame_id(self):
        data = self.tros(interaction('14918'), interaction('14919', 100.4)).reader().read()
        self.assertEqual(data['tros_source_frame'], 14919)
        self.assertEqual(data['tros_source_frame_raw'], '14919')
        self.assertEqual(data['count'], 2)

    def test_tros_string_frame_validation(self):
        for value in ('', '-1', '+1', '1.0', ' 1', '01', '١', '9'*20, str(2**63), True, 1.5):
            with self.subTest(value=value), self.assertRaises(m.SourceError):
                self.tros(first=interaction(value)).reader().read()
        with self.assertRaises(m.SourceError):
            self.tros(interaction('14918'), interaction('14918', 100.4)).reader().read()

    def test_tros_zero(self):
        data = self.tros(interaction(count=0), interaction(11, 100.4, 0)).reader().read()
        self.assertEqual(data['count'], 0)

    def test_tros_stale_inactive_mismatched_or_old(self):
        for changes in ({'stale': True}, {'active': False}, {'updated_at': 90}, {'count': 3},
                        {'people': [{'session_id': 1, 'missing_seconds': 3}, {'session_id': 2, 'missing_seconds': 0}]},
                        {'people': [{'session_id': 1, 'missing_seconds': 0}]*2}):
            with self.subTest(changes=changes), self.assertRaises(m.SourceError):
                self.tros(first=dict(interaction(), **changes)).reader().read()

    def test_tros_frozen_source_despite_yolo_frame_progress(self):
        with self.assertRaisesRegex(m.SourceError, 'TROS来源帧未前进'):
            self.tros(second=interaction(10, 100.4)).reader().read()

    def test_http_failure_is_explicit_source_error(self):
        reader = m.PeopleReader()
        with patch.object(reader.opener, 'open', side_effect=URLError('test unreachable')):
            with self.assertRaises(m.SourceError) as caught:
                reader.read()
        self.assertEqual(caught.exception.code, 'SOURCE_UNAVAILABLE')

    def test_no_remote_or_token_url(self):
        for url in ('http://192.168.1.10:8080', 'https://127.0.0.1', 'http://user:pass@localhost', 'http://localhost/?token=x'):
            with self.assertRaises(ValueError):
                m.PeopleReader(url)


class RPCTests(unittest.TestCase):
    def server(self, reader=None):
        server = m.MCPServer(reader or Samples().reader())
        init = self.call(server, 'initialize', {'protocolVersion': '2024-11-05', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'}})
        self.assertEqual(init['result']['protocolVersion'], '2024-11-05')
        return server

    @staticmethod
    def call(server, method, params=None):
        return server.handle({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}})

    def test_init_ping_tools_call(self):
        server = self.server()
        self.assertEqual(self.call(server, 'ping')['result'], {})
        tool = self.call(server, 'tools/list')['result']['tools'][0]
        self.assertEqual(tool['name'], 'get_people_count')
        self.assertTrue(tool['annotations']['readOnlyHint'])
        result = self.call(server, 'tools/call', {'name': 'get_people_count'})['result']
        self.assertFalse(result['isError'])
        self.assertEqual(json.loads(result['content'][0]['text'])['count'], 2)

    def test_source_failure_is_tool_error_without_fake_zero(self):
        server = self.server(Samples(second=status(1, 100.4)).reader())
        result = self.call(server, 'tools/call', {'name': 'get_people_count'})['result']
        self.assertTrue(result['isError'])
        data = json.loads(result['content'][0]['text'])
        self.assertEqual(data['error_code'], 'NO_FRAME_PROGRESS')
        self.assertNotIn('count', data)

    def test_rpc_errors_and_notifications(self):
        server = self.server()
        self.assertEqual(self.call(server, 'unknown')['error']['code'], -32601)
        self.assertEqual(self.call(server, 'tools/call', {'name': 'get_people_count', 'arguments': {'url': 'remote'}})['error']['code'], -32602)
        self.assertEqual(self.call(m.MCPServer(), 'tools/list')['error']['code'], -32002)
        self.assertIsNone(server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'}))
        self.assertEqual(server.handle([])['error']['code'], -32600)

    def test_newline_transport_only_json_no_notification_output(self):
        stream = io.StringIO('{bad}\n{"jsonrpc":"2.0","method":"notifications/initialized"}\n{"jsonrpc":"2.0","id":7,"method":"ping"}\n')
        out = io.StringIO()
        m.serve(self.server(), stream, out)
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['error']['code'], -32700)
        self.assertEqual(rows[1], {'jsonrpc': '2.0', 'id': 7, 'result': {}})

    def test_executable_stdio_ping(self):
        result = subprocess.run([sys.executable, str(MODULE)], input='{"jsonrpc":"2.0","id":"p","method":"ping"}\n', text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)['result'], {})
        self.assertEqual(result.stderr, '')


if __name__ == '__main__':
    unittest.main(verbosity=2)
