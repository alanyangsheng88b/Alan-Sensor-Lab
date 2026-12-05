import tempfile
from pathlib import Path
from unittest import TestCase,mock

from scene_memory import local_memory as m
from scene_memory.episodic import Store


class SourceTests(TestCase):
    def test_stale_and_faulty_status_rejected(self):
        with mock.patch.object(m,'get',side_effect=[{},dict(error='camera read failed')]):
            with self.assertRaises(ValueError):m.sample()

    def test_query_missing_evidence_never_invents_history(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'m.sqlite3')
            try:
                for question in ('过去十分钟是否有人出现？','上一次有人离开是什么时候？','今天有哪些已确认的场景事件？'):
                    r=m.answer(store,question,now=1700000000)
                    self.assertEqual(r['status'],'unknown')
                self.assertEqual(m.answer(store,'这个人是谁')['status'],'unsupported_query')
            finally:store.close()
