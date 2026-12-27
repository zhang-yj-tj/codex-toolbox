"""Only synthetic SSH streams and disposable files."""
from pathlib import Path
import base64
import hashlib
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugins/lhomedesk-debug'))
from remotedebug.upload import BLOCK, command, source, transfer


class UploadTests(unittest.TestCase):
    def test_static_receiver_has_no_user_code_injection(self):
        line=command('安装包 %TEMP% & calc.zip', b'payload', 'F123')
        self.assertNotIn('calc',line)
        self.assertNotIn('%',line)
        self.assertEqual(line.count('"'),2)
        compile(line.split('"')[1], '<receiver>', 'exec')
        self.assertLess(len(line),4096)

    def test_explicit_source_limits(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'普通文件.zip'
            path.write_bytes(b'1234')
            self.assertEqual(source(path),(path.name,b'1234'))
            with patch('remotedebug.upload.LIMIT',3),self.assertRaises(RuntimeError):
                source(path)
            with self.assertRaises(RuntimeError):
                source(Path(folder))

    def simulate(self,start=0,fault='',data=None):
        data=data if data is not None else b'\x00\xffAB' * 5000
        dest=bytearray(data[:start])
        receipts=[]
        partial=[]
        sent=[]
        digest=lambda b:hashlib.sha256(b).hexdigest()
        def call(params):
            args=params['arguments']
            self.assertEqual(args['session'],'ssh')
            if params['name']=='read_ssh':
                if not partial:
                    msg=('OK:'+digest(dest) if len(data)==len(dest) else
                         'P:'+str(len(dest))+':'+digest(dest))
                    if fault=='prefix':msg='P:0:'+digest(b'bad')
                    if fault=='final':msg='OK:'+digest(b'wrong')
                    partial.extend(['\x1b[2K'+sent[0]+':'+msg,':END\r\n'])
                return dict(state='connected',text=partial.pop(0),next_offset=args['offset']+1,dropped=0)
            text=args['text']
            if not sent:
                sent.append(re.search(r'(F[a-f0-9]{12})\r$',text)[1])
            else:
                self.assertNotRegex(text,r'[\r\n]')
                chunk=base64.b64decode(text[64:],validate=True)
                self.assertLessEqual(len(chunk),BLOCK)
                self.assertEqual(digest(chunk),text[:64])
                dest.extend(chunk)
            return dict(state='unknown' if fault=='ack' else 'acknowledged',request_id=args['request_id'])
        with patch('remotedebug.upload.time.sleep'):
            transfer(call,'ssh',('plain.zip',data),receipts.append)
        self.assertEqual(bytes(dest),data)
        self.assertEqual(receipts[-1]['sha256'],digest(data))
        return receipts

    def test_resume_and_completed_file(self):
        self.assertEqual(self.simulate(127)[0]['verified'],127)
        self.assertEqual(len(self.simulate(20000)),1)
        self.assertEqual(self.simulate(data=b'')[0]['bytes'],0)

    def test_unknown_ack_and_incorrect_hash_stop(self):
        for cause,code in [('prefix','UPLOAD_PREFIX_MISMATCH'),('final','UPLOAD_HASH_MISMATCH'),('ack','UPLOAD_INPUT_UNKNOWN')]:
            with self.subTest(cause=cause),self.assertRaisesRegex(RuntimeError,code):
                self.simulate(fault=cause)
