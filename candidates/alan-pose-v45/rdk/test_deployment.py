"""Safety gates execute locally; no esptool or SSH invocation."""
import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from esp_application import CAPACITY, SNAPSHOT, partition_ok, plan


class DeploymentGates(unittest.TestCase):
    def test_live_partition_and_protection_bounds(self):
        raw = bytearray(SNAPSHOT)
        self.assertFalse(partition_ok(raw))
        struct.pack_into('<HBBII', raw, 0x8000, 0x50aa, 0, 0, 0x10000, CAPACITY)
        self.assertTrue(partition_ok(raw))
        struct.pack_into('<I', raw, 0x8008, CAPACITY*3)
        self.assertFalse(partition_ok(raw))

    def test_exact_sha_and_application_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'app.bin'
            data = b'\xe9'+bytes(4096)
            p.write_bytes(data)
            result = plan(p, hashlib.sha256(data).hexdigest())
            self.assertEqual(result['offset'], 0x10000)
            self.assertEqual(result['erase_end_exclusive'], 0x12000)
            self.assertFalse(result['partition_table_write'])
            with self.assertRaises(ValueError):
                plan(p, '0'*64)
            p.write_bytes(b'\xe9'+bytes(CAPACITY))
            with self.assertRaises(ValueError):
                plan(p)
            p.write_bytes(b'not application')
            with self.assertRaises(ValueError):
                plan(p)


if __name__ == '__main__':
    unittest.main()
