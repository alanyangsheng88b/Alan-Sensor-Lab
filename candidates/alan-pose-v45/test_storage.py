"""Safety tests use generated Flash bytes, never real hardware."""
import unittest
from storage import FLASH, APP, make_table, partitions, plan


class StorageTest(unittest.TestCase):
    def snapshot(self):
        data=bytearray(b'\xff'*FLASH)
        data[0x8000:0x9000]=make_table(0x100000,cache=False)
        data[APP]=0xe9
        data[0x9000:0x9010]=b'protected NVS!!!'
        return bytes(data)

    def test_single_factory_and_protected_addresses(self):
        d=plan(self.snapshot(),b'\xe9candidate')
        self.assertEqual(len([p for p in d['new_partitions'] if p['type']==0]),1)
        self.assertEqual(d['new_partitions'][2]['size'],0xFF0000)
        self.assertEqual(d['writes'][0],{'offset':0x8000,'erase_end_exclusive':0x9000})
        self.assertFalse(d['nvs_write'])

    def test_history_authorization_is_not_general_bypass(self):
        with self.assertRaisesRegex(ValueError,'exact verified backup'):
            plan(self.snapshot(),b'\xe9x',allow_archived_history=True)

    def test_no_cache_with_maximum_factory(self):
        with self.assertRaises(ValueError):make_table(0xFF0000,cache=True)

    def test_short_backup_rejected(self):
        with self.assertRaises(ValueError):plan(self.snapshot()[:0x110000],b'\xe9x')

    def test_unknown_data_in_expanded_factory_rejected(self):
        data=bytearray(self.snapshot());data[0x110000]=0
        with self.assertRaisesRegex(ValueError,'unrecognized Flash data'):
            plan(bytes(data),b'\xe9x')

    def test_unknown_data_in_new_cache_rejected(self):
        data=bytearray(self.snapshot());data[0xF00000]=0
        with self.assertRaisesRegex(ValueError,'unrecognized Flash data'):
            plan(bytes(data),b'\xe9x')

    def test_corrupt_table_rejected(self):
        data=bytearray(self.snapshot());data[0x8005]^=1
        with self.assertRaises(ValueError):partitions(data)

    def test_moved_nvs_rejected(self):
        import hashlib
        table=bytearray(make_table());table[4:8]=(0xa000).to_bytes(4,'little')
        table[12:16]=(0x5000).to_bytes(4,'little')
        table[3*32+16:3*32+32]=hashlib.md5(table[:3*32]).digest()
        with self.assertRaises(ValueError):plan(self.snapshot(),b'\xe9x',bytes(table))

    def test_rollback_to_historical_single_factory(self):
        current=bytearray(self.snapshot());current[0x8000:0x9000]=make_table()
        old=make_table(0x100000,cache=False)
        d=plan(bytes(current),b'\xe9old',old)
        self.assertEqual(d['new_partitions'][2]['size'],0x100000)

    def test_oversize_firmware_rejected(self):
        with self.assertRaises(ValueError):plan(self.snapshot(),b'\xe9'+b'x'*0x100000,make_table(0x100000,cache=False))


if __name__=='__main__':unittest.main()
