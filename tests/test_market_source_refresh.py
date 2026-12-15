from pathlib import Path
import json,shutil,subprocess,sys,tempfile,unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'plugins/toolbox-manager'))
from toolbox.manager import Manager
from toolbox.storage import ToolboxError

@unittest.skipUnless(shutil.which('git'),'Git source refresh integration')
class MarketSourceRefreshTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.base=Path(self.temp.name);self.source=self.base/'publisher';self.source.mkdir()
  self.url='https://git.example.invalid/toolbox.git';self.cache=self.base/'native-market'
  self.git(self.source,'init','-b','main');self.git(self.source,'config','user.name','Test');self.git(self.source,'config','user.email','test@example.invalid')
  (self.source/'README.md').write_text('initial',encoding='utf-8');self.commit(self.source)
  self.git(self.base,'clone','--no-hardlinks',str(self.source),str(self.cache))
  self.git(self.cache,'remote','set-url','origin',self.url)
  self.git(self.cache,'config','url.'+self.source.as_posix()+'.insteadOf',self.url)
  self.metadata=self.cache/'.codex-marketplace-install.json'
  self.metadata.write_text(json.dumps({'source_type':'git','source':self.url,'ref_name':'main','sparse_paths':[],'revision':self.git(self.cache,'rev-parse','HEAD'),'future_field':'preserved'}),encoding='utf-8')
  self.manager=Manager(None,self.base/'home')
 def git(self,folder,*args):
  return subprocess.run(['git','-c','safe.directory='+str(folder),'-C',str(folder),*args],check=True,capture_output=True,text=True,encoding='utf-8').stdout.strip()
 def commit(self,folder):
  self.git(folder,'add','.');self.git(folder,'-c','user.name=Test','-c','user.email=test@example.invalid','commit','-m','fixture')
 def publish(self):
  (self.source/'README.md').write_text('new release',encoding='utf-8');self.commit(self.source)
  return self.git(self.source,'rev-parse','HEAD')
 def test_fast_forward_preserves_other_caches_and_metadata_and_repeats_without_rewrite(self):
  other=self.base/'installed-cache/other';other.parent.mkdir();other.write_bytes(b'existing plugin')
  stamp=other.stat().st_mtime_ns;revision=self.publish()
  self.assertEqual(self.manager._refresh_market_source(self.cache,self.url),revision)
  self.assertEqual((self.cache/'README.md').read_text(),'new release')
  metadata=json.loads(self.metadata.read_text());self.assertEqual(metadata['revision'],revision);self.assertEqual(metadata['future_field'],'preserved')
  metadata_stamp=self.metadata.stat().st_mtime_ns
  self.manager._refresh_market_source(self.cache,self.url)
  self.assertEqual(self.metadata.stat().st_mtime_ns,metadata_stamp)
  self.assertEqual(other.read_bytes(),b'existing plugin');self.assertEqual(other.stat().st_mtime_ns,stamp)
 def test_local_changes_block_before_fetch_and_are_preserved(self):
  self.publish();(self.cache/'README.md').write_text('local work',encoding='utf-8');before=self.metadata.read_bytes()
  with self.assertRaisesRegex(ToolboxError,'local changes'):self.manager._refresh_market_source(self.cache,self.url)
  self.assertEqual((self.cache/'README.md').read_text(),'local work');self.assertEqual(self.metadata.read_bytes(),before)
  self.assertFalse((self.cache/'.git/FETCH_HEAD').exists())
 def test_diverged_history_is_not_reset_or_overwritten(self):
  (self.cache/'local.txt').write_text('local commit',encoding='utf-8')
  self.git(self.cache,'add','local.txt');self.git(self.cache,'-c','user.name=Test','-c','user.email=test@example.invalid','commit','-m','local work')
  before=self.git(self.cache,'rev-parse','HEAD');metadata=self.metadata.read_bytes();self.publish()
  with self.assertRaises(ToolboxError):self.manager._refresh_market_source(self.cache,self.url)
  self.assertEqual(self.git(self.cache,'rev-parse','HEAD'),before);self.assertEqual(self.metadata.read_bytes(),metadata)
 def test_source_or_ref_mismatch_is_not_silently_migrated(self):
  with self.assertRaisesRegex(ToolboxError,'origin differs'):self.manager._refresh_market_source(self.cache,'https://another.example.invalid/repo.git')
  data=json.loads(self.metadata.read_text());data['ref_name']='other';self.metadata.write_text(json.dumps(data))
  with self.assertRaisesRegex(ToolboxError,'metadata differs'):self.manager._refresh_market_source(self.cache,self.url)
 def test_command_timeouts_have_actionable_errors_without_raw_paths(self):
  with patch('toolbox.manager.subprocess.run',side_effect=subprocess.TimeoutExpired('private-path',60)):
   with self.assertRaisesRegex(ToolboxError,'Git request timed out'):self.manager._git(self.cache,['fetch'])
  with patch('toolbox.manager.shutil.which',return_value='codex.exe'),patch('toolbox.manager.subprocess.run',side_effect=subprocess.TimeoutExpired('private-path',120)):
   with self.assertRaisesRegex(ToolboxError,'Codex command timed out'):self.manager._codex(['plugin','list','--marketplace','codex-toolbox','--json'])
