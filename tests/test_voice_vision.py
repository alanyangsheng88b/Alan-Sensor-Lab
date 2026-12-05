import importlib.util
import json
from pathlib import Path
import threading
import unittest

spec=importlib.util.spec_from_file_location('vision',Path(__file__).resolve().parents[1]/'voice/vision.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class Source:
    def __init__(self): self.n=0; self.stale=False; self.age='10'; self.jpeg=b'\xff\xd8test\xff\xd9'; self.off=False; self.paths=[]
    def __call__(self,path):
        self.paths.append(path)
        if path=='/status':
            self.n+=1
            return json.dumps({'frames':self.n,'published_unix':100+self.n/1000,
                               'model':'tros-body','error':'offline' if self.off else '',
                               'uptime_s':self.n}).encode(),{}
        return self.jpeg, {'Content-Type':'image/jpeg','X-Capture-To-Send-Ms':self.age}

class VisionTests(unittest.TestCase):
    def reader(self,s=None,p=None,**kw):
        s=s or Source()
        return m.SceneReader(fetch=s,provider=p,clock=lambda:100.1,sleep=lambda x:None,**kw)
    def test_capture_reuses_only_existing_http_endpoints(self):
        s=Source(); f=self.reader(s).capture()
        self.assertEqual(s.paths,['/status','/snapshot.jpg','/status'])
        self.assertIsNone(f['exact_source_frame']);self.assertEqual(f['image_kind'],'annotated_detector_snapshot')
    def test_no_provider_no_capture_or_upload(self):
        s=Source()
        with self.assertRaises(m.VisionError) as c:self.reader(s).describe('看到了什么')
        self.assertEqual(c.exception.code,'VLM_NOT_CONFIGURED');self.assertEqual(s.paths,[])
    def test_stale_or_missing_age_refused(self):
        for age in ('3000','nan','-1','oops'):
            s=Source();s.age=age
            with self.subTest(age=age),self.assertRaises(m.VisionError):self.reader(s).capture()
    def test_invalid_jpeg_refused(self):
        s=Source();s.jpeg=b'not-image'
        with self.assertRaises(m.VisionError):self.reader(s).capture()
    def test_stalled_status_refused(self):
        s=Source()
        def fetch(path):
            raw,head=s(path)
            if path=='/status':raw=json.dumps({'frames':1,'published_unix':100,'model':'tros-body'}).encode()
            return raw,head
        with self.assertRaises(m.VisionError) as c:self.reader(fetch).capture()
        self.assertEqual(c.exception.code,'NO_FRAME_PROGRESS')
    def test_provider_receives_real_bytes_and_question(self):
        calls=[];s=Source()
        def provider(j,q,**kw): calls.append((j,q,kw));return {'answer':'测试替身回答','model':'fixture','image_uploaded':False}
        r=self.reader(s,provider).describe('左边有什么？')
        self.assertEqual(calls[0][0],s.jpeg);self.assertEqual(calls[0][1],'左边有什么？')
        self.assertFalse(r['cached']);self.assertIsNone(r['exact_source_frame'])
    def test_camera_fails_during_provider_answer_rejected(self):
        s=Source()
        def provider(*a,**kw):s.off=True;return {'answer':'不可交付'}
        with self.assertRaises(m.VisionError):self.reader(s,provider).describe('画面')
    def test_provider_exception_redacts_details(self):
        def provider(*a,**kw):raise RuntimeError('secret')
        with self.assertRaises(m.VisionError) as c:self.reader(p=provider).describe('画面')
        self.assertNotIn('secret',str(c.exception))
    def test_timeout_preserves_concurrency_limit_until_worker_ends(self):
        release=threading.Event()
        def provider(*a,**kw):release.wait(2);return {'answer':'迟到结果'}
        r=self.reader(p=provider,timeout=.02)
        try:
            with self.assertRaises(m.VisionError) as c:r.describe('画面')
            self.assertEqual(c.exception.code,'VLM_TIMEOUT')
            with self.assertRaises(m.VisionError) as c:r.describe('画面')
            self.assertEqual(c.exception.code,'VISION_BUSY')
        finally:release.set()
    def test_cache_requires_fresh_capture_and_exact_image_and_question(self):
        s=Source();calls=[]
        def provider(*a,**kw):calls.append(1);return {'answer':'测试回答'}
        r=self.reader(s,provider)
        r.describe('画面');self.assertTrue(r.describe('画面')['cached']);self.assertEqual(len(calls),1)
        s.jpeg=b'\xff\xd8changed\xff\xd9';self.assertFalse(r.describe('画面')['cached']);self.assertEqual(len(calls),2)
        s.off=True
        with self.assertRaises(m.VisionError):r.describe('画面')
    def test_late_model_result_rejected(self):
        ticks=[0.0]
        def provider(*a,**kw):ticks[0]=21.0;return {'answer':'过期回答'}
        r=self.reader(p=provider,monotonic=lambda:ticks[0])
        with self.assertRaises(m.VisionError) as c:r.describe('画面')
        self.assertEqual(c.exception.code,'STALE_RESULT')
    def test_model_switch_during_capture_rejected(self):
        s=Source()
        def fetch(path):
            raw,h=s(path)
            if path=='/status' and s.n>1:
                row=json.loads(raw);row['model']='yolov5';raw=json.dumps(row).encode()
            return raw,h
        with self.assertRaises(m.VisionError) as c:self.reader(fetch).capture()
        self.assertEqual(c.exception.code,'NO_FRAME_PROGRESS')
    def test_source_redirects_disabled(self):
        self.assertIsNone(m.NoRedirect().redirect_request(None,None,302,'',{},'https://external.invalid'))
    def test_external_source_url_refused(self):
        with self.assertRaises(ValueError):m.SceneReader('http://example.com:8080')
    def test_question_validation(self):
        for q in ('',' '*2,42,'x'*501):
            with self.subTest(q=type(q)),self.assertRaises(m.VisionError):self.reader(p=lambda *a,**k:{}).describe(q)

if __name__=='__main__':unittest.main()
