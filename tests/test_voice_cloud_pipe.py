"""Offline transport tests: fake WebSockets + real RPC dispatcher, no cloud or devices."""
import asyncio
import contextlib
import importlib.util
import io
import json
import logging
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

VOICE = Path(__file__).resolve().parents[1] / 'voice'
sys.path.insert(0, str(VOICE))
try:
    spec = importlib.util.spec_from_file_location('tested_voice_cloud_pipe', VOICE / 'cloud_pipe.py')
    pipe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pipe)
    import mcp_server as core
finally:
    sys.path.pop(0)

# Deliberately fake token, never a user credential.
ENDPOINT = 'wss://example.invalid/mcp/?token=FAKE_TOKEN_MUST_NOT_APPEAR'
INIT = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
        'params': {'protocolVersion': '2024-11-05', 'capabilities': {},
                   'clientInfo': {'name': 'offline-test', 'version': '1'}}}
CALL = {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
        'params': {'name': 'get_people_count', 'arguments': {}}}
ANSWER = {'count': 2, 'model': 'yolov5', 'source_frame': 42,
          'source': 'http://127.0.0.1:8080/status', 'source_published_unix': 100,
          'screen': {'online': True, 'matches_current_count_and_model': True},
          'speech_verified': False}


class FakeReader:
    def __init__(self, error=False):
        self.error = error
        self.calls = 0

    def read(self):
        self.calls += 1
        if self.error:
            raise core.SourceError('STALE_SOURCE', '模拟过期，不得猜人数')
        return dict(ANSWER)


class FakeSocket:
    def __init__(self, messages=()):
        self.messages = list(messages)
        self.sent = []

    async def __aiter__(self):
        for message in self.messages:
            yield json.dumps(message) if not isinstance(message, str) else message

    async def send(self, data):
        self.sent.append(json.loads(data))


class FakeConnection:
    def __init__(self, outcome):
        self.outcome = outcome

    async def __aenter__(self):
        if isinstance(self.outcome, Exception):
            # Production suppresses transport-library logging, which may contain the token.
            logging.getLogger('websockets').warning('fake private connection: %s', ENDPOINT)
            raise self.outcome
        return self.outcome

    async def __aexit__(self, *_):
        return False


class FakeWebSockets:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.connections = []

    def connect(self, endpoint, **kwargs):
        self.connections.append((endpoint, kwargs))
        if not self.outcomes:
            raise AssertionError('Unexpected reconnect: sleep cancellation should bound the test')
        return FakeConnection(self.outcomes.pop(0))


class ConfigTests(unittest.TestCase):
    def config(self, directory, endpoint=ENDPOINT, mode=0o600):
        path = Path(directory) / 'endpoint.json'
        path.write_text(json.dumps({'endpoint': endpoint}))
        path.chmod(mode)
        return path

    def test_0600_wss_token_config_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(pipe.read_config(self.config(directory)), ENDPOINT)

    def test_group_or_other_permissions_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            for mode in (0o644, 0o640, 0o620, 0o660, 0o604):
                with self.subTest(mode=oct(mode)), self.assertRaises(ValueError):
                    pipe.read_config(self.config(directory, mode=mode))

    def test_owner_readonly_0400_is_private_and_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(pipe.read_config(self.config(directory, mode=0o400)), ENDPOINT)

    def test_insecure_or_userinfo_or_fragment_endpoint_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            for endpoint in ('ws://example.invalid/mcp', 'https://example.invalid/mcp',
                             'wss:///missing-host', 'wss://user@example.invalid/mcp',
                             'wss://user:pass@example.invalid/mcp',
                             'wss://example.invalid/mcp#fragment'):
                with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                    pipe.read_config(self.config(directory, endpoint))


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, outcomes, stop_after_sleeps, reader=None):
        fake_ws = FakeWebSockets(outcomes)
        reader = reader or FakeReader()
        waits, output, errors, logs = [], io.StringIO(), io.StringIO(), io.StringIO()
        handler = logging.StreamHandler(logs)
        logger = logging.getLogger('websockets')
        old_disabled = logger.disabled
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        self.addCleanup(setattr, logger, 'disabled', old_disabled)

        async def fake_sleep(seconds):
            waits.append(seconds)
            if len(waits) >= stop_after_sleeps:
                raise asyncio.CancelledError()

        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'config.json'
            config.write_text(json.dumps({'endpoint': ENDPOINT}))
            config.chmod(0o600)
            state_path = Path(directory) / 'state.json'
            with (patch.dict(sys.modules, {'websockets': fake_ws}),
                  patch.object(pipe, 'PeopleReader', return_value=reader),
                  patch.object(pipe.asyncio, 'sleep', new=fake_sleep),
                  contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors)):
                with self.assertRaises(asyncio.CancelledError):
                    await pipe.run(config, state_path, 'http://127.0.0.1:8080')
            state = json.loads(state_path.read_text())
            self.assertEqual(stat.S_IMODE(state_path.stat().st_mode), 0o600)
            all_output = output.getvalue() + errors.getvalue() + logs.getvalue() + state_path.read_text()
            self.assertNotIn(ENDPOINT, all_output)
            self.assertNotIn('FAKE_TOKEN_MUST_NOT_APPEAR', all_output)
            self.assertFalse(state['mac_relay'])
        return SimpleNamespace(websockets=fake_ws, waits=waits, state=state,
                               reader=reader, stdout=output.getvalue())

    async def test_first_failure_reconnects_and_rpc_responses_return_to_websocket(self):
        socket = FakeSocket([INIT, {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                             {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'}, CALL,
                             {'jsonrpc': '2.0', 'id': 4, 'method': 'ping'}])
        result = await self.exercise([OSError('connect failed at ' + ENDPOINT), socket], 2)
        self.assertEqual(len(result.websockets.connections), 2)
        self.assertEqual(result.waits, [1, 1])
        self.assertEqual([r['id'] for r in socket.sent], [1, 3, 2, 4])
        self.assertEqual(socket.sent[1]['result']['tools'][0]['name'], 'get_people_count')
        tool = socket.sent[2]['result']
        self.assertFalse(tool['isError'])
        self.assertEqual(json.loads(tool['content'][0]['text'])['count'], 2)
        self.assertEqual(result.reader.calls, 1)
        self.assertEqual(result.state['tool_calls'], 1)
        self.assertTrue(result.state['last_call_ok'])
        self.assertEqual(result.state['last_result']['source_frame'], 42)
        self.assertEqual(result.state['status'], 'RECONNECTING')
        self.assertEqual(result.state['error_type'], 'ConnectionError')
        self.assertEqual(result.websockets.connections[1][1]['max_size'], 65536)

    async def test_normal_websocket_end_waits_before_each_reconnect(self):
        result = await self.exercise([FakeSocket(), FakeSocket()], 2)
        self.assertEqual(result.waits, [1, 1])
        self.assertEqual(len(result.websockets.connections), 2)
        self.assertEqual(result.state['tool_calls'], 0)

    async def test_connection_failures_back_off_exponentially_and_cap(self):
        failures = [OSError('private URL ' + ENDPOINT) for _ in range(8)]
        result = await self.exercise(failures, 8)
        self.assertEqual(result.waits, [1, 2, 4, 8, 16, 32, 60, 60])
        self.assertEqual(len(result.websockets.connections), 8)
        self.assertNotIn('private URL', result.stdout)
        self.assertIn('OSError', result.stdout)

    async def test_source_tool_error_returns_iserror_without_fake_zero(self):
        socket = FakeSocket([INIT, CALL])
        result = await self.exercise([socket], 1, FakeReader(error=True))
        tool = socket.sent[1]['result']
        self.assertTrue(tool['isError'])
        answer = json.loads(tool['content'][0]['text'])
        self.assertEqual(answer['error_code'], 'STALE_SOURCE')
        self.assertNotIn('count', answer)
        self.assertFalse(result.state['last_call_ok'])
        self.assertNotIn('last_result', result.state)

    async def test_malformed_json_gets_parse_error_and_stream_continues(self):
        socket = FakeSocket(['{broken', {'jsonrpc': '2.0', 'id': 4, 'method': 'ping'}])
        await self.exercise([socket], 1)
        self.assertEqual(socket.sent[0]['error']['code'], -32700)
        self.assertEqual(socket.sent[1], {'jsonrpc': '2.0', 'id': 4, 'result': {}})


if __name__ == '__main__':
    unittest.main(verbosity=2)
