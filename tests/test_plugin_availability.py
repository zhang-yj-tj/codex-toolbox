"""Real cross-process contention must wait without replaying business actions."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
HOLDER='''import importlib.util,sys,time
from pathlib import Path
from contextlib import ExitStack
state,home,kind,name,ready,release=sys.argv[1:]
spec=importlib.util.spec_from_file_location('fixture_state',state);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
with ExitStack() as stack:
 stack.enter_context(module.lock(home,name) if kind=='agy' else module.lock(home))
 Path(ready).write_text('ready')
 deadline=time.monotonic()+15
 while not Path(release).exists() and time.monotonic()<deadline:time.sleep(.02)
'''


class AvailabilityTests(unittest.TestCase):
    def check_wait(self,kind,task_id=None):
        path=ROOT/'plugins'/('antigravity-bridge/bridge/state.py' if kind=='agy' else 'git-publisher/publisher/state.py')
        spec=importlib.util.spec_from_file_location('availability_'+kind,path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix='toolbox-availability-') as directory:
            home=Path(directory)/'state';ready=Path(directory)/'ready';release=Path(directory)/'release'
            name='state-'+task_id if task_id else 'operation'
            process=subprocess.Popen([sys.executable,'-B','-c',HOLDER,str(path),str(home),kind,name,str(ready),str(release)],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            timer=None
            try:
                deadline=time.monotonic()+5
                while not ready.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.02)
                self.assertTrue(ready.exists(),'Synthetic lock holder did not start')
                args={'wait_ms':60}
                if task_id:args['task_id']=task_id
                waiting=module.wait_available(home,**args)
                self.assertEqual(waiting['state'],'waiting');self.assertFalse(waiting['available'])
                self.assertEqual(waiting['retry_after_ms'],500)
                # Another chat exits its critical section; this same waiter resumes.
                timer=threading.Timer(.15,lambda:release.write_text('release'));timer.start()
                args['wait_ms']=1500
                available=module.wait_available(home,**args)
                self.assertEqual(available['state'],'available');self.assertTrue(available['available'])
                if kind=='agy':
                    self.assertFalse(available['task_started']);self.assertFalse(available['turn_completion_verified'])
                else:self.assertFalse(available['operation_executed'])
                self.assertEqual(list(home.glob('*.json')),[])
            finally:
                release.write_text('release')
                if timer:timer.join(timeout=2)
                try:out,err=process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill();out,err=process.communicate(timeout=5)
                self.assertEqual(process.returncode,0,err.decode(errors='replace'))

    def test_publisher_cross_process_wait_and_resume(self):self.check_wait('publisher')
    def test_bridge_global_cross_process_wait_and_resume(self):self.check_wait('agy')
    def test_bridge_task_cross_process_wait_and_resume(self):self.check_wait('agy','a'*32)

    def test_wait_bounds_are_not_unlimited_or_boolean(self):
        for relative in ('git-publisher/publisher/state.py','antigravity-bridge/bridge/state.py'):
            spec=importlib.util.spec_from_file_location('bounded_wait',ROOT/'plugins'/relative)
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            for value in (True,0,-1,15001,1.1):
                with self.assertRaises(ValueError):module.wait_available('unused-availability-home',wait_ms=value)

    def test_stdio_tools_advertise_and_execute_safe_wait(self):
        for plugin in ('git-publisher','antigravity-bridge'):
            with self.subTest(plugin=plugin),tempfile.TemporaryDirectory(prefix='availability-stdio-') as directory:
                calls=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25'}},
                       {'jsonrpc':'2.0','id':2,'method':'tools/list'},
                       {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'wait_for_availability','arguments':{'wait_ms':1}}},
                       {'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'wait_for_availability','arguments':{'wait_ms':15001}}}]
                process=subprocess.run([sys.executable,'-X','utf8','-B',str(ROOT/'plugins'/plugin/'main.py'),'--home',directory,'--stdio'],
                    input=('\n'.join(json.dumps(x) for x in calls)+'\n').encode(),capture_output=True,timeout=10,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                self.assertEqual(process.returncode,0,process.stderr.decode(errors='replace'))
                replies=[json.loads(line) for line in process.stdout.splitlines()]
                definition=next(t for t in replies[1]['result']['tools'] if t['name']=='wait_for_availability')
                self.assertTrue(definition['annotations']['readOnlyHint'])
                result=json.loads(replies[2]['result']['content'][0]['text'])
                self.assertEqual(result['state'],'available')
                self.assertTrue(replies[3]['result']['isError'])


if __name__=='__main__':unittest.main()
