from pathlib import Path
import base64
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugins/toolbox-manager'))
from toolbox.manager import Manager
from toolbox.services import runtime_path
from toolbox.storage import read_json, tree_digest


class WatermarksTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='watermarks-test-')
        self.base = Path(self.temp.name)
        self.home = self.base / 'toolbox'
        self.manager = Manager(ROOT, self.home)
        self.manager.install('watermarks-remover', register=False)
        self.entry = ROOT / 'plugins/watermarks-remover/main.py'
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(('WATERMARKS_', 'MARKLLM_', 'NOAI_', 'MARKDIFFUSION_', 'SYNTHID_'))}

    def tearDown(self):
        self.manager.service('stop', 'watermarks-service')
        self.temp.cleanup()

    def client(self, *args):
        return subprocess.run([sys.executable, '-B', str(self.entry), '--home', str(self.home), *map(str,args)],
            capture_output=True, text=True, encoding='utf-8', env=self.env, timeout=30)

    def request(self, path, body=None, auth=True):
        runtime = read_json(runtime_path(self.home, 'watermarks-service'))
        headers = {'Content-Type':'application/json'}
        if auth: headers['Authorization'] = 'Bearer ' + runtime['token']
        req = urllib.request.Request(f"http://127.0.0.1:{runtime['port']}{path}", headers=headers,
            data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=10) as response:
            return json.load(response)

    def test_service_auth_identity_and_idempotent_lifecycle(self):
        first = self.manager.service('start','watermarks-service')
        second = self.manager.service('start','watermarks-service')
        self.assertTrue(first['changed'])
        self.assertFalse(second['changed'])
        self.assertEqual(first['instance'],second['instance'])
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/health',auth=False)
        self.assertEqual(error.exception.code,401)
        self.assertEqual(self.request('/health')['service'],'watermarks-service')
        self.assertEqual(self.client('health').returncode,0)
        self.assertEqual(self.request('/capabilities')['text_rewrite_executor'],'codex-skill')
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/watermark',{'text':'no generation'})
        self.assertEqual(error.exception.code,404)

    def test_text_cleanup_never_requires_or_runs_a_rewrite_backend(self):
        self.manager.service('start','watermarks-service')
        source = self.base/'notes.txt'
        text = 'Hello\u200bWorld 中文\u3000排版 👩\u200d💻'
        source.write_text(text,encoding='utf-8')
        out = self.base/'result.txt'
        first = self.client('clean',source,'--output',out)
        self.assertEqual(first.returncode,0,first.stderr)
        self.assertEqual(out.read_text(encoding='utf-8'),'HelloWorld 中文\u3000排版 👩\u200d💻')
        self.assertEqual(source.read_text(encoding='utf-8'),text)
        result=json.loads(first.stdout)
        self.assertFalse(result['report']['layer_b']['applied'])
        stamp=out.stat().st_mtime_ns
        second=self.client('clean',source,'--output',out)
        self.assertEqual(second.returncode,0,second.stderr)
        self.assertFalse(json.loads(second.stdout)['changed'])
        self.assertEqual(out.stat().st_mtime_ns,stamp)
        body={'name':'notes.txt','file':base64.b64encode(source.read_bytes()).decode(),
              'options':{'strategy':'paraphrase@0.8'}}
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.request('/clean',body)
        self.assertEqual(error.exception.code,400)

    def test_png_metadata_removal_preserves_pixel_stream(self):
        def chunk(name,data):
            return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data)&0xffffffff)
        pixels=zlib.compress(b'\x00\xff\x00\x00')
        data=(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1,1,8,2,0,0,0))
              +chunk(b'tEXt',b'Software\x00OpenAI DALL-E')+chunk(b'IDAT',pixels)+chunk(b'IEND',b''))
        source=self.base/'image.png'; source.write_bytes(data)
        self.manager.service('start','watermarks-service')
        result=self.client('clean',source)
        self.assertEqual(result.returncode,0,result.stderr)
        cleaned=(self.base/'image.cleaned.png').read_bytes()
        self.assertNotIn(b'OpenAI',cleaned)
        self.assertIn(chunk(b'IDAT',pixels),cleaned)
        self.assertEqual(source.read_bytes(),data)

    def test_offline_service_does_not_modify_existing_output(self):
        source=self.base/'notes.txt'; source.write_text('hello',encoding='utf-8')
        output=self.base/'result.txt'; output.write_text('keep me',encoding='utf-8')
        result=self.client('clean',source,'--output',output)
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(output.read_text(encoding='utf-8'),'keep me')

    def test_standalone_text_skill_runs_without_service(self):
        source=self.base/'notes.txt'; source.write_text('hello\u200bworld',encoding='utf-8')
        output=self.base/'cleaned.txt'
        result=self.client('text-clean','--',source,'-o',output,'--no-normalize-spaces')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(output.read_text(encoding='utf-8'),'helloworld')
        inspect=self.client('text-inspect','--','--stylometry','--json',output)
        self.assertEqual(inspect.returncode,0,inspect.stderr)
        self.assertIn('stylometry',json.loads(inspect.stdout))

    def test_pinned_originals_and_runtime_adaptations(self):
        plugin=ROOT/'plugins/watermarks-remover'
        provenance=read_json(plugin/'UPSTREAM.json')
        import hashlib
        self.assertEqual(hashlib.sha256((plugin/'upstream-source.zip').read_bytes()).hexdigest(),provenance['archive_sha256'])
        with zipfile.ZipFile(plugin/'upstream-source.zip') as archive:
            for name in provenance['service_scripts']:
                current=(ROOT/'services/watermarks-service/scripts'/f'{name}.py').read_bytes()
                original=archive.read(f'service/scripts/{name}.py')
                if name=='server': self.assertNotEqual(current,original)
                else: self.assertEqual(current,original,name)
        for name in ('remove-ai-marks','clean-user-facing-text'):
            self.assertIn('allow_implicit_invocation: true',(plugin/'skills'/name/'agents/openai.yaml').read_text())

    def test_humanizer_source_evidence_and_complete_skill_routes(self):
        import hashlib
        import re
        plugin=ROOT/'plugins/watermarks-remover'
        provenance=read_json(plugin/'HUMANIZERS.json')
        archive_path=plugin/provenance['archive']
        self.assertEqual(hashlib.sha256(archive_path.read_bytes()).hexdigest(),provenance['archive_sha256'])
        with zipfile.ZipFile(archive_path) as archive:
            for source in provenance['sources']:
                name=source['runtime_skill']
                original=archive.read(name+'/SKILL.md')
                self.assertEqual(hashlib.sha256(original).hexdigest(),source['original_skill_sha256'])
                self.assertEqual((plugin/'skills'/name/'LICENSE').read_bytes(),archive.read(name+'/LICENSE').replace(b'\r\n',b'\n'))
                self.assertNotEqual((plugin/'skills'/name/'SKILL.md').read_bytes(),original)
        names={'remove-ai-marks','clean-user-facing-text','humanizer','humanizer-zh'}
        self.assertEqual({p.name for p in (plugin/'skills').iterdir() if p.is_dir()},names)
        for name in names:
            directory=plugin/'skills'/name
            self.assertIn('allow_implicit_invocation: true',(directory/'agents/openai.yaml').read_text(encoding='utf-8'))
            text=(directory/'SKILL.md').read_text(encoding='utf-8')
            for target in re.findall(r'\[[^\]]+\]\(([^)]+)\)',text):
                if '://' not in target and not target.startswith('#'):
                    self.assertTrue((directory/target.split('#')[0]).is_file(),f'{name}: {target}')
        english=(plugin/'skills/humanizer/SKILL.md').read_text(encoding='utf-8')
        self.assertIn('Do not add facts from memory.',english)
        self.assertIn('WM-NORMALIZE-01',english)
        self.assertNotIn('you can add a fact you know to be true',english)


if __name__=='__main__':
    unittest.main()
