#!/usr/bin/env python3
"""RDK-local, read-only MCP stdio core. Python stdlib only; no cloud transport."""
import argparse
import json
import math
import sys
import time
import urllib.request
from urllib.parse import urlsplit

MODELS = {'yolov5', 'yolov8', 'yolov10', 'yolov8-seg', 'tros-body'}
VERSIONS = ('2024-11-05', '2025-03-26', '2025-06-18')
DESCRIPTION = ('查询当前真实摄像头人数。每次回答人数前必须调用本工具，只按本次成功返回的count/model/source时间播报；'
               'isError时明确说明检测不可用或已过期，不猜人数、不把失败说成零人、不引用历史回答。'
               'TROS只统计人体会话，不把头/脸/手算人。screen只代表已认证ACK；matches_current_count_and_model不是true时，'
               '不得声称屏幕显示与本次人数一致。实际语音播报尚未经本工具验证。')

class SourceError(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(message)


def integer(value, name, minimum=0, maximum=2**63-1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise SourceError('INVALID_SOURCE', name + '无效')
    return value


def frame_identifier(value):
    # Existing tros_live_worker serializes frame_id with str(i).
    if isinstance(value, str):
        if (not value or len(value) > 19 or not value.isascii() or not value.isdecimal()
                or (len(value) > 1 and value[0] == '0')):
            raise SourceError('INVALID_SOURCE', 'TROS source_frame不是规范十进制帧号')
        value = int(value)
    return integer(value, 'TROS source_frame', 0)


def fresh_timestamp(value, now, name, maximum_age):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise SourceError('INVALID_SOURCE', name + '缺失或无效')
    if not -0.5 <= now-value <= maximum_age:
        raise SourceError('STALE_SOURCE', name + '过期或时钟异常')
    return value


class PeopleReader:
    def __init__(self, base_url='http://127.0.0.1:8080', sample_interval=0.5,
                 fetch=None, clock=time.time, sleep=time.sleep):
        u = urlsplit(base_url)
        if (u.scheme != 'http' or u.hostname not in ('127.0.0.1', 'localhost', '::1')
                or u.username or u.password or u.query or u.fragment or u.path not in ('', '/')):
            raise ValueError('仅允许RDK本机HTTP服务地址，无认证信息或额外路径')
        if not 0.1 <= sample_interval <= 2:
            raise ValueError('sample_interval须在0.1..2秒')
        self.base = base_url.rstrip('/')
        self.interval = sample_interval
        self.clock, self.sleep = clock, sleep
        self.fetch = fetch or self._http
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _http(self, path):
        try:
            with self.opener.open(self.base + path, timeout=3) as response:
                raw = response.read(1024*1024+1)
                if len(raw) > 1024*1024:
                    raise SourceError('INVALID_SOURCE', '检测状态响应过大')
                result = json.loads(raw)
        except SourceError:
            raise
        except (OSError, ValueError):
            raise SourceError('SOURCE_UNAVAILABLE', 'RDK本机检测接口不可用；不能确认人数') from None
        if not isinstance(result, dict):
            raise SourceError('INVALID_SOURCE', '检测状态必须为对象')
        return result

    def _status(self):
        s = self.fetch('/status')
        if not isinstance(s, dict) or s.get('error') or s.get('model_error'):
            raise SourceError('SOURCE_ERROR', '检测服务报告错误；不能确认人数')
        if not isinstance(s.get('model'), str) or s['model'] not in MODELS or s.get('requested_model', s['model']) != s['model']:
            raise SourceError('MODEL_NOT_READY', '检测模型无效或正在切换')
        integer(s.get('frames'), 'frames', 1)
        fresh_timestamp(s.get('published_unix'), self.clock(), 'published_unix', 2.5)
        if s['model'] != 'tros-body':
            rows = s.get('detections')
            if not isinstance(rows, list) or any(not isinstance(d, dict) or not isinstance(d.get('name'), str) for d in rows):
                raise SourceError('INVALID_SOURCE', '检测结果缺失；不能把缺失结果当零人')
        return s

    def _interaction(self):
        s = self.fetch('/interaction')
        if (not isinstance(s, dict) or s.get('error') or s.get('active') is not True
                or s.get('model') != 'tros-body' or s.get('stale') is not False
                or not isinstance(s.get('server_instance'), str) or not s['server_instance']):
            raise SourceError('STALE_TROS', 'TROS人体会话未激活、过期或错误')
        fresh_timestamp(s.get('updated_at'), self.clock(), 'TROS updated_at', 2)
        s = dict(s)
        s['source_frame_raw'] = s.get('source_frame')
        s['source_frame'] = frame_identifier(s.get('source_frame'))
        count = integer(s.get('count'), 'TROS count', 0, 9999)
        people = s.get('people')
        if not isinstance(people, list) or len(people) != count:
            raise SourceError('INVALID_TROS', 'TROS人数与人体会话列表不一致')
        identities = set()
        for person in people:
            if not isinstance(person, dict):
                raise SourceError('INVALID_TROS', 'TROS人体会话无效')
            identity = integer(person.get('session_id'), 'TROS session_id', 1)
            if identity in identities:
                raise SourceError('INVALID_TROS', 'TROS人体会话重复')
            identities.add(identity)
            missing = person.get('missing_seconds')
            if type(missing) not in (int, float) or not math.isfinite(missing) or not 0 <= missing <= 1.5:
                raise SourceError('STALE_TROS', 'TROS人体会话已超出保留窗口')
        return s

    def _screen(self, status, count, now):
        w = status.get('wireless')
        w = w if isinstance(w, dict) else {}
        age, stamp, seq, frame = (w.get(k) for k in ('ack_age_s', 'last_ack_unix', 'last_ack_seq', 'rdk_frame'))
        finite = lambda x: type(x) in (int, float) and math.isfinite(x)
        online = (w.get('esp_online') is True and w.get('status') == 'RUNNING' and not w.get('error')
                  and finite(age) and 0 <= age < 3 and finite(stamp) and -0.5 <= now-stamp < 3
                  and type(seq) is int and seq > 0 and type(frame) is int and 0 < frame <= status['frames'])
        matches = (online and type(w.get('people')) is int and w['people'] == count and w.get('model') == status['model'])
        return {'online': bool(online), 'matches_current_count_and_model': bool(matches),
                'ack_seq': seq if online else None, 'ack_source_frame': frame if online else None,
                'ack_age_s': age if online else None, 'ack_people': w.get('people') if online else None,
                'ack_model': w.get('model') if online else None,
                'meaning': '已认证的应用ACK；未独立确认LCD物理显示或语音播报'}

    def read(self):
        first = self._status()
        first_tros = self._interaction() if first['model'] == 'tros-body' else None
        self.sleep(self.interval)
        second = self._status()
        if (first['model'] != second['model'] or second['frames'] <= first['frames']
                or second['published_unix'] <= first['published_unix']):
            raise SourceError('NO_FRAME_PROGRESS', '两次采样帧未前进或模型变化；不能确认当前人数')
        if first.get('server_instance') != second.get('server_instance'):
            raise SourceError('SOURCE_RESTARTED', '检测服务在采样期间重启')
        interaction = None
        if first_tros is not None:
            interaction = self._interaction()
            if (interaction.get('server_instance') != first_tros.get('server_instance')
                    or interaction['source_frame'] <= first_tros['source_frame']
                    or interaction['updated_at'] <= first_tros['updated_at']):
                raise SourceError('NO_TROS_PROGRESS', 'TROS来源帧未前进或服务变化')
            count = interaction['count']
        else:
            count = sum(d['name'] == 'person' for d in second['detections'])
            integer(count, 'person count', 0, 9999)
        now = self.clock()
        # Recheck after the final request so slow HTTP cannot turn stale samples into fresh evidence.
        fresh_timestamp(second['published_unix'], now, 'published_unix', 2.5)
        if interaction is not None:
            fresh_timestamp(interaction['updated_at'], now, 'TROS updated_at', 2)
        return {'count': count, 'model': second['model'], 'source': self.base + '/status',
                'source_frame': second['frames'], 'source_published_unix': second['published_unix'],
                'sampled_unix': now, 'freshness': '两次实时采样帧号前进且来源时间未过期',
                'count_basis': 'TROS人体会话（含最长1.5秒漏检保留）' if interaction else 'name=person检测框；不含头/脸/手',
                'tros_source_frame': interaction['source_frame'] if interaction is not None else None,
                'tros_updated_at': interaction['updated_at'] if interaction is not None else None,
                'tros_source_frame_raw': interaction['source_frame_raw'] if interaction is not None else None,
                'screen': self._screen(second, count, now), 'speech_verified': False}


class MCPServer:
    def __init__(self, reader=None, vision=None):
        self.reader = reader or PeopleReader()
        self.vision = vision
        self.initialized = False

    @staticmethod
    def error(ident, code, message):
        return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': code, 'message': message}}

    def handle(self, request):
        if (not isinstance(request, dict) or request.get('jsonrpc') != '2.0'
                or not isinstance(request.get('method'), str)
                or ('id' in request and (type(request['id']) not in (int, str) and request['id'] is not None))):
            return self.error(None, -32600, 'Invalid Request')
        if 'id' not in request:  # JSON-RPC notifications never receive a reply.
            return None
        ident, method = request['id'], request['method']
        params = request.get('params', {})
        if not isinstance(params, dict):
            return self.error(ident, -32602, 'Invalid params')
        if method == 'ping':
            result = {}
        elif method == 'initialize':
            version = params.get('protocolVersion')
            if not isinstance(version, str) or not isinstance(params.get('capabilities'), dict) or not isinstance(params.get('clientInfo'), dict):
                return self.error(ident, -32602, 'initialize requires protocolVersion, capabilities and clientInfo')
            self.initialized = True
            result = {'protocolVersion': version if version in VERSIONS else VERSIONS[0],
                      'capabilities': {'tools': {'listChanged': False}},
                      'serverInfo': {'name': 'digua-yolo-voice-readonly', 'version': '1.0.0'},
                      'instructions': DESCRIPTION}
        elif not self.initialized:
            return self.error(ident, -32002, 'Server not initialized')
        elif method == 'tools/list':
            if params.get('cursor'):
                return self.error(ident, -32602, 'No pagination cursor')
            result = {'tools': [{'name': 'get_people_count', 'description': DESCRIPTION,
                               'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
                               'annotations': {'readOnlyHint': True, 'destructiveHint': False, 'openWorldHint': False}},
                              {'name': 'vision.describe_scene',
                               'description': 'Alan视觉问答：按需读取真实摄像头当前画面回答场景、左右位置、可见物品和姿态。必须传入用户问题。模型不可用时说明无法确认，不用人数结果编造场景。左右以画面为准；单帧不推断持续动作或意图。',
                               'inputSchema': {'type': 'object', 'properties': {'question': {'type': 'string', 'minLength': 1, 'maxLength': 500}}, 'required': ['question'], 'additionalProperties': False},
                               'annotations': {'readOnlyHint': True, 'destructiveHint': False, 'openWorldHint': True}}]}
        elif method == 'tools/call':
            if params.get('name') == 'vision.describe_scene':
                arguments = params.get('arguments', {})
                if (not isinstance(arguments, dict) or set(arguments) != {'question'}
                        or not isinstance(arguments.get('question'), str)
                        or not 1 <= len(arguments['question'].strip()) <= 500):
                    return self.error(ident, -32602, 'question must be a nonempty string up to 500 characters')
                try:
                    if self.vision is None:
                        raise SourceError('VLM_NOT_CONFIGURED', '视觉理解尚未启用；不能确认画面内容')
                    data = self.vision.describe(arguments['question'].strip())
                    result = {'isError': False, 'content': [{'type': 'text', 'text': json.dumps(data, ensure_ascii=False, allow_nan=False)}]}
                except Exception as exc:
                    result = {'isError': True, 'content': [{'type': 'text', 'text': json.dumps(
                        {'error_code': getattr(exc, 'code', 'VISION_UNAVAILABLE'),
                         'message': exc.message if isinstance(exc, SourceError) else '视觉服务不可用，暂时无法确认画面；请勿猜测'}, ensure_ascii=False)}]}
                return {'jsonrpc': '2.0', 'id': ident, 'result': result}
            if params.get('name') != 'get_people_count' or params.get('arguments', {}) != {}:
                return self.error(ident, -32602, 'Unknown tool or invalid arguments')
            try:
                data = self.reader.read()
                result = {'isError': False, 'content': [{'type': 'text', 'text': json.dumps(data, ensure_ascii=False, allow_nan=False)}]}
            except SourceError as exc:
                result = {'isError': True, 'content': [{'type': 'text', 'text': json.dumps(
                    {'error_code': exc.code, 'message': exc.message, 'instruction': '请说明暂时无法确认人数，不猜测、不播报历史或零人'}, ensure_ascii=False)}]}
        else:
            return self.error(ident, -32601, 'Method not found')
        return {'jsonrpc': '2.0', 'id': ident, 'result': result}


def serve(server, stdin=sys.stdin, stdout=sys.stdout):
    for line in stdin:
        try:
            request = json.loads(line)
        except (ValueError, RecursionError):
            response = server.error(None, -32700, 'Parse error')
        else:
            response = server.handle(request)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False, allow_nan=False) + '\n')
            stdout.flush()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--base-url', default='http://127.0.0.1:8080')
    ap.add_argument('--sample-interval', type=float, default=0.5)
    args = ap.parse_args()
    serve(MCPServer(PeopleReader(args.base_url, args.sample_interval)))


if __name__ == '__main__':
    main()
