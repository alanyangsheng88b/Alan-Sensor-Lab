"""Offline persistence and input validation checks; no RDK changes."""
import tempfile
import unittest
from pathlib import Path
from annotation_store import read_store, save_person, add_record

class AnnotationTests(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.path = Path(self.t.name) / "annotations.json"
    def tearDown(self):
        self.t.cleanup()
    def test_empty_and_persistent(self):
        self.assertEqual(read_store(self.path)["people"], {})
        save_person(self.path, "person-1", "Alan")
        add_record(self.path, "person-1", "挥手", "右手抬起", 9.92)
        data = read_store(self.path)
        self.assertEqual(data["people"]["person-1"], "Alan")
        self.assertEqual(data["records"][0]["pose"], "挥手")
        self.assertEqual(data["records"][0]["person_name"], "Alan")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
    def test_invalid_does_not_clobber(self):
        save_person(self.path, "person-1", "Alan")
        with self.assertRaises(ValueError):
            add_record(self.path, "", "x"*101, "")
        with self.assertRaises(ValueError):
            save_person(self.path, "a\nb", "invalid")
        self.assertEqual(read_store(self.path)["people"], {"person-1": "Alan"})
    def test_record_cap(self):
        for i in range(204):
            add_record(self.path, "", "动作"+str(i), "", None)
        self.assertEqual(len(read_store(self.path)["records"]), 200)
        self.assertEqual(read_store(self.path)["records"][0]["pose"], "动作203")

if __name__ == "__main__":
    unittest.main()
