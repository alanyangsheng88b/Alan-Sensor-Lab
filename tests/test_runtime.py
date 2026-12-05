"""Local SSH socket regressions; no credentials or remote device required."""
import importlib.util
import json
import shutil
import socket
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


class TestControlDirectory(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='rdk-ssh-test-',dir='/private/tmp')
  self.root=Path(self.temp.name)
  (self.root/'scripts').mkdir()
  (self.root/'.run').mkdir()
  source=Path(__file__).resolve().parents[1]/'scripts/runtime.py'
  shutil.copyfile(source,self.root/'scripts/runtime.py')
  (self.root/'connection.json').write_text(json.dumps({'host':'192.0.2.1','local_port':8765}))
  self.control=self.root/'control/ssh-192.0.2.1'
  (self.root/'.run/ssh-session.json').write_text(json.dumps({'host':'192.0.2.1','control_path':str(self.control)}))
  spec=importlib.util.spec_from_file_location('isolated_runtime',self.root/'scripts/runtime.py')
  self.runtime=importlib.util.module_from_spec(spec)
  spec.loader.exec_module(self.runtime)

 def tearDown(self):
  self.temp.cleanup()

 def test_cached_path_with_missing_parent_can_bind_real_socket(self):
  self.assertFalse(self.control.parent.exists())
  self.runtime.ssh_options()
  self.assertEqual(stat.S_IMODE(self.control.parent.stat().st_mode),0o700)
  with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
   listener.bind(str(self.control)+'.temporary')

 def test_cleanup_and_loose_permissions_are_repaired(self):
  self.runtime.ssh_options()
  self.control.parent.rmdir()
  self.runtime.ssh_options()
  self.control.parent.chmod(0o777)
  self.runtime.ssh_options()
  self.assertEqual(stat.S_IMODE(self.control.parent.stat().st_mode),0o700)

 def test_existing_socket_is_preserved(self):
  self.runtime.ssh_options()
  with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
   listener.bind(str(self.control))
   inode=self.control.stat().st_ino
   self.runtime.ssh_options()
   self.assertEqual(self.control.stat().st_ino,inode)

 def test_symlink_is_rejected_without_changing_target_permissions(self):
  destination=self.root/'other'
  destination.mkdir(mode=0o755)
  before=destination.stat().st_mode
  self.control.parent.symlink_to(destination,target_is_directory=True)
  with self.assertRaises(RuntimeError):self.runtime.ssh_options()
  self.assertEqual(destination.stat().st_mode,before)

 def test_password_fallback_recreates_directory_after_failed_key_attempt(self):
  calls=[]
  def ssh_run(cmd,**kwargs):
   calls.append(cmd)
   if '-M' in cmd:
    self.assertTrue(self.control.parent.is_dir())
    if 'BatchMode=yes' in cmd:self.control.parent.rmdir()
   return SimpleNamespace(returncode=1)
  discovery=SimpleNamespace(find=lambda cfg,run:cfg['host'])
  with patch.dict('sys.modules',{'discovery':discovery}),patch.object(self.runtime.subprocess,'run',side_effect=ssh_run),patch.object(self.runtime.sys.stdin,'isatty',return_value=True),patch('builtins.print'):
   self.runtime.ensure_ssh()
  self.assertIn('NumberOfPasswordPrompts=1',calls[-1])


if __name__=='__main__':unittest.main()
