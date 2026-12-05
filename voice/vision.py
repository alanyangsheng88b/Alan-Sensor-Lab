"""Read the detector's existing annotated JPEG; never opens a camera or enables a VLM."""
import hashlib
import json
import math
import threading
import time
import urllib.request
from urllib.parse import urlsplit


class VisionError(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(message)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class SceneReader:
    def __init__(self, base_url='http://127.0.0.1:8080', provider=None,
                 fetch=None, clock=time.time, monotonic=time.monotonic,
                 sleep=time.sleep, timeout=15, max_answer_age=20, cache_ttl=1):
        u = urlsplit(base_url)
        if (u.scheme != 'http' or u.hostname not in ('127.0.0.1', 'localhost', '::1')
                or u.username or u.password or u.query or u.fragment or u.path not in ('', '/')):
            raise ValueError('仅允许RDK本机HTTP检测接口')
        if not 0 < timeout <= 20 or not 0 <= cache_ttl <= 2 or not 0 < max_answer_age <= 25:
            raise ValueError('视觉超时或缓存参数无效')
        self.base, self.provider = base_url.rstrip('/'), provider
        self.clock, self.monotonic, self.sleep = clock, monotonic, sleep
        self.timeout, self.max_answer_age, self.cache_ttl = timeout, max_answer_age, cache_ttl
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        self.fetch = fetch or self._http
        self._busy = threading.Lock()
        self._cache = None

    def _http(self, path):
        try:
            with self.opener.open(self.base + path, timeout=3) as r:
                limit = 2*1024*1024 if path.endswith('.jpg') else 1024*1024
                raw = r.read(limit+1)
                if len(raw) > limit:
                    raise VisionError('INVALID_IMAGE', '摄像头接口响应过大')
                return raw, dict(r.headers)
        except VisionError:
            raise
        except Exception:
            raise VisionError('SOURCE_UNAVAILABLE', '摄像头画面接口不可用，不能确认画面') from None

    def _status(self):
        raw, _ = self.fetch('/status')
        try:
            s = json.loads(raw)
            stamp, frames = s['published_unix'], s['frames']
            valid = (not s.get('error') and not s.get('model_error')
                     and isinstance(s.get('model'), str) and s['model']
                     and s.get('requested_model', s['model']) == s['model']
                     and type(frames) is int and frames > 0
                     and type(stamp) in (int, float) and math.isfinite(stamp)
                     and -.5 <= self.clock()-stamp <= 2.5)
            if not valid:
                raise ValueError()
            return s
        except (ValueError, TypeError, KeyError):
            raise VisionError('STALE_SOURCE', '摄像头检测状态过期、错误或模型未就绪') from None

    @staticmethod
    def _progress(first, last):
        if (last['frames'] <= first['frames'] or last['published_unix'] <= first['published_unix']
                or first['model'] != last['model']
                or first.get('server_instance') != last.get('server_instance')
                or (isinstance(first.get('uptime_s'), (int, float))
                    and isinstance(last.get('uptime_s'), (int, float))
                    and last['uptime_s'] < first['uptime_s'])):
            raise VisionError('NO_FRAME_PROGRESS', '摄像头帧未前进或服务发生变化，不能确认当前画面')

    def capture(self):
        first = self._status()
        start = self.monotonic()
        jpeg, headers = self.fetch('/snapshot.jpg')
        elapsed = self.monotonic()-start
        headers = {k.lower(): v for k, v in headers.items()}
        try:
            age = float(headers['x-capture-to-send-ms'])/1000 + elapsed
            if not math.isfinite(age) or not 0 <= age <= 2.5:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise VisionError('STALE_IMAGE', '画面缺少有效采集时效或已经过期') from None
        if (not isinstance(jpeg, bytes) or not 4 <= len(jpeg) <= 2*1024*1024
                or not jpeg.startswith(b'\xff\xd8') or not jpeg.endswith(b'\xff\xd9')
                or headers.get('content-type', '').split(';')[0].strip() != 'image/jpeg'):
            raise VisionError('INVALID_IMAGE', '画面不是有效的JPEG接口响应')
        received = self.monotonic()
        self.sleep(.15)
        last = self._status()
        self._progress(first, last)
        if age + self.monotonic()-received > 2.5:
            raise VisionError('STALE_IMAGE', '画面校验期间已经过期')
        return {'jpeg': jpeg, 'sha256': hashlib.sha256(jpeg).hexdigest(),
                'received_monotonic': received, 'sampled_unix': self.clock(),
                'capture_age_at_receive_s': age, 'source': self.base+'/snapshot.jpg',
                'image_kind': 'annotated_detector_snapshot', 'model': last['model'],
                'status_frame_before': first['frames'], 'status_frame_after': last['frames'],
                'exact_source_frame': None, 'frame_binding': '状态帧范围仅作活性校验；接口未提供JPEG精确帧号',
                '_status': last}

    def describe(self, question):
        if not isinstance(question, str) or not question.strip() or len(question) > 500:
            raise VisionError('INVALID_QUESTION', '请提供1至500字的画面问题')
        if self.provider is None:
            raise VisionError('VLM_NOT_CONFIGURED', '视觉模型尚未配置或未获图像处理授权；目前不能理解画面')
        if not self._busy.acquire(blocking=False):
            raise VisionError('VISION_BUSY', '上一视觉请求仍在处理，请稍后再问')
        handed_off = False
        try:
            frame = self.capture()
            key = (question.strip(), frame['sha256'])
            if self._cache and self._cache[0] == key and self.monotonic()-self._cache[1] <= self.cache_ttl:
                result = dict(self._cache[2])
                result.update(cached=True, sampled_unix=frame['sampled_unix'],
                              image_age_s=round(frame['capture_age_at_receive_s'] + self.monotonic()-frame['received_monotonic'], 3),
                              status_frame_before=frame['status_frame_before'], status_frame_after=frame['status_frame_after'])
                return result
            done, box = threading.Event(), {}
            def call():
                try:
                    box['value'] = self.provider(frame['jpeg'], question.strip(), timeout=self.timeout)
                except Exception:
                    box['failed'] = True
                finally:
                    done.set()
                    self._busy.release()
            worker = threading.Thread(target=call, daemon=True)
            worker.start(); handed_off = True
            if not done.wait(self.timeout):
                raise VisionError('VLM_TIMEOUT', '视觉模型超时，无法确认画面；请稍后重试')
            if box.get('failed'):
                raise VisionError('VLM_UNAVAILABLE', '视觉模型调用失败，无法确认画面')
            result = box['value']
            if not isinstance(result, dict) or not isinstance(result.get('answer'), str) or not result['answer'].strip():
                raise VisionError('INVALID_VLM_RESULT', '视觉模型未返回有效回答')
            age = frame['capture_age_at_receive_s'] + self.monotonic()-frame['received_monotonic']
            if age > self.max_answer_age:
                raise VisionError('STALE_RESULT', '视觉处理完成时图片已过期，不能作为当前画面回答')
            # A camera failure during inference must never return an apparently current answer.
            self.sleep(.15)
            current = self._status()
            self._progress(frame['_status'], current)
            if frame['capture_age_at_receive_s'] + self.monotonic()-frame['received_monotonic'] > self.max_answer_age:
                raise VisionError('STALE_RESULT', '最终校验时图片已过期')
            age = frame['capture_age_at_receive_s'] + self.monotonic()-frame['received_monotonic']
            result = dict(result)
            result.update(question=question.strip(), cached=False, image_age_s=round(age, 3),
                          source=frame['source'], image_sha256=frame['sha256'],
                          sampled_unix=frame['sampled_unix'], image_kind=frame['image_kind'],
                          exact_source_frame=None, frame_binding=frame['frame_binding'],
                          status_frame_before=frame['status_frame_before'],
                          status_frame_after=frame['status_frame_after'],
                          meaning='按需单帧视觉回答，非持续视频理解；图中含检测叠加标注')
            self._cache = key, self.monotonic(), dict(result)
            return result
        finally:
            if not handed_off:
                self._busy.release()
