"""The market EXE path rejects unknown bytes and inspects nested archives."""
from pathlib import Path
import hashlib, io, marshal, struct, sys, unittest, zipfile, zlib
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugins/git-publisher'))
from publisher import market_exe, market_review

PATH = 'plugins/colab-compute/colab-login.exe'
def fixture(payload=b'clean synthetic member'):
    part = zlib.compress(payload)
    pyz = b'PYZ\0' + b'\0'*4 + struct.pack('!i', 12 + len(part)) + part + marshal.dumps([('example', (0, 12, len(part)))])
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED) as z: z.writestr('example.pyc', b'synthetic zip member')
    entries=[('exe_ui',b's',b'synthetic script'),('PYZ.pyz',b'z',pyz),('base_library.zip',b'x',buf.getvalue())]
    content=b''; toc=b''
    for name,kind,body in entries:
        offset=len(content); content+=body
        encoded=name.encode()+b'\0'; size=market_exe.TOC.size+len(encoded)
        toc+=market_exe.TOC.pack(size,offset,len(body),len(body),0,kind)+encoded
    length=len(content)+len(toc)+market_exe.COOKIE.size
    return b'MZsyntheticboot'+content+toc+market_exe.COOKIE.pack(market_exe.MAGIC,length,len(content),len(toc),312,b'python312.dll')

class MarketExeTests(unittest.TestCase):
    def check(self, data, secrets=()):
        with patch.dict(market_exe.PINS,{PATH:hashlib.sha256(data).hexdigest()},clear=True):
            return market_exe.inspect(data,PATH,secrets)
    def test_nested_members_are_examined(self):
        result=self.check(fixture())
        self.assertGreaterEqual(result['members_checked'], 6)
    def test_nested_saved_secret_is_rejected(self):
        marker=b'synthetic-private-marker-921383'
        with self.assertRaisesRegex(ValueError,'SECRET_FOUND'):
            self.check(fixture(marker),[marker])
    def test_utf16_encoded_saved_secret_is_rejected(self):
        marker = 'synthetic-private-marker-921383'
        with self.assertRaisesRegex(ValueError, 'SECRET_FOUND'):
            self.check(fixture(marker.encode('utf-16le')), [marker])
    def test_unreviewed_modified_and_other_exe_are_rejected(self):
        data=fixture()
        with patch.dict(market_exe.PINS,{PATH:hashlib.sha256(data).hexdigest()},clear=True):
            with self.assertRaisesRegex(ValueError,'REVIEW_REQUIRED'): market_exe.inspect(data+b'x',PATH,[])
            with self.assertRaisesRegex(ValueError,'REVIEW_REQUIRED'): market_review.scan_path('plugins/example/not-reviewed.exe')
    def test_bad_archive_is_rejected_even_if_pinned(self):
        with self.assertRaisesRegex(ValueError,'ARCHIVE_INVALID'):
            self.check(b'MZsynthetic')

if __name__ == '__main__': unittest.main()
