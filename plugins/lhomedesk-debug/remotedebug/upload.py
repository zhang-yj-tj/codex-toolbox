"""One explicit upload on a fresh, chat-authorized LHomeDesk Windows SSH terminal."""
import base64
import hashlib
import re
import time
import uuid
from pathlib import Path

from .state import plain_path

BLOCK = 9216
LIMIT = 24 * 1024 * 1024
# The receiver is static. No source path, payload bytes or executable user input
# are interpolated into Python source. Arguments are restricted to hex and digits.
RECEIVER = r"""import sys,os,ctypes,hashlib,base64,stat
from pathlib import Path
key,total,hexname,tag=sys.argv[1:]
name=bytes.fromhex(hexname).decode('utf8')
root=Path(os.environ['LOCALAPPDATA'])
def check(test):
 if not test:raise ValueError()
def ordinary(p):
 s=p.lstat()
 check(not s.st_file_attributes & 1024 and (stat.S_ISDIR(s.st_mode) or (stat.S_ISREG(s.st_mode) and s.st_nlink==1)))
def reply(msg):
 sys.stdout.buffer.write((tag+':'+msg+':END\r\n').encode());sys.stdout.buffer.flush()
w=ctypes.windll.kernel32
h=w.GetStdHandle(-10)
m=ctypes.c_ulong()
check(w.GetConsoleMode(h,ctypes.byref(m)))
try:
 check(w.SetConsoleMode(h,m.value&~6))
 check(root.is_absolute() and len(root.drive)==2 and Path(name).name==name and not Path(name).is_reserved())
 ordinary(root)
 for sub in ('CodexToolbox','lhomedesk-debug','incoming',key):
  root=root/sub;root.mkdir(exist_ok=True);ordinary(root)
 dest=root/name
 part=root/('.upload-'+hashlib.sha256(name.encode()).hexdigest()[:20]+'.part')
 if not dest.exists():
  if part.exists():ordinary(part)
  with part.open('a+b') as f:
   f.seek(0);prefix=hashlib.sha256(f.read())
   while f.tell()<int(total):
    reply('P:'+str(f.tell())+':'+prefix.hexdigest())
    n=min(9216,int(total)-f.tell())
    frame=sys.stdin.buffer.read(64+4*((n+2)//3))
    data=base64.b64decode(frame[64:],validate=True)
    check(len(data)==n and hashlib.sha256(data).hexdigest().encode()==frame[:64])
    f.write(data);f.flush();prefix.update(data)
   check(f.tell()==int(total) and prefix.hexdigest()==key)
   os.fsync(f.fileno())
  part.rename(dest)
 ordinary(dest)
 check(dest.stat().st_size==int(total) and hashlib.sha256(dest.read_bytes()).hexdigest()==key)
 reply('OK:'+key)
except Exception:
 reply('FAILED')
finally:
 w.SetConsoleMode(h,m.value)
"""


def source(path):
    path = plain_path(Path(path).absolute())
    name = path.name
    if (not path.is_file() or path.stat().st_size > LIMIT or len(name.encode()) > 140
            or name.startswith('.upload-') or path.is_reserved()
            or re.search(r'[\x00-\x1f<>:"/\\|?*]', name) or name.endswith((' ', '.'))):
        raise RuntimeError('UPLOAD_INVALID_FILE')
    data = path.read_bytes()
    if len(data) > LIMIT:
        raise RuntimeError('UPLOAD_FILE_TOO_LARGE')
    return name, data


def command(name, data, tag):
    # One cmd.exe line; static code uses single quotes and backslash escapes.
    body = RECEIVER.replace('\\', '\\\\').replace("'", "\\'").replace('\n', '\\n')
    digest = hashlib.sha256(data).hexdigest()
    return f'python -I -B -c "exec(\'{body}\')" {digest} {len(data)} {name.encode().hex()} {tag}\r'


def transfer(call, session, artifact, emit):
    name, data = artifact
    digest = hashlib.sha256(data).hexdigest()
    tag = 'F' + uuid.uuid4().hex[:12]
    receipt = re.compile(tag + r':(P:(\d+):([a-f0-9]{64})|OK:([a-f0-9]{64})|FAILED):END')
    offset = 0
    expected = None
    prefix = hashlib.sha256()
    last = 0

    def send(text):
        request = uuid.uuid4().hex
        result = call({'name': 'send_ssh', 'arguments': dict(session=session, text=text, request_id=request)})
        if result.get('state') != 'acknowledged' or result.get('request_id') != request:
            raise RuntimeError('UPLOAD_INPUT_UNKNOWN')

    send(command(name, data, tag))
    while True:
        deadline = time.monotonic() + 25
        buf = ''
        while True:
            if time.monotonic() > deadline:
                raise RuntimeError('UPLOAD_RECEIPT_TIMEOUT')
            time.sleep(.15)
            row = call({'name': 'read_ssh', 'arguments': dict(session=session, offset=offset, limit=65536)})
            if row.get('state') != 'connected' or row.get('dropped'):
                raise RuntimeError('UPLOAD_TRANSPORT_LOST')
            offset = row['next_offset']
            buf = (buf + row['text'])[-32768:]
            clear = re.sub(r'\x1b\][^\x07]*\x07|\x1b\[[0-?]*[ -/]*[@-~]|[\r\n\b]', '', buf)
            match = receipt.search(clear)
            if match:
                break
        if match[1] == 'FAILED':
            raise RuntimeError('UPLOAD_REMOTE_VERIFICATION_FAILED')
        if match[4]:
            if match[4] != digest or expected not in (None, len(data)):
                raise RuntimeError('UPLOAD_HASH_MISMATCH')
            emit(dict(event='uploaded', bytes=len(data), sha256=digest,
                      folder=r'%LOCALAPPDATA%\CodexToolbox\lhomedesk-debug\incoming' + '\\' + digest))
            return
        pos = int(match[2])
        if pos >= len(data) or (expected is not None and pos != expected):
            raise RuntimeError('UPLOAD_POSITION_MISMATCH')
        prefix.update(data[last:pos])
        if prefix.hexdigest() != match[3]:
            raise RuntimeError('UPLOAD_PREFIX_MISMATCH')
        if expected is None or pos // 262144 != last // 262144:
            emit(dict(event='upload_progress', verified=pos, total=len(data)))
        chunk = data[pos:pos + BLOCK]
        last, expected = pos, pos + len(chunk)
        # No per-line input or echo. Wait for a receiver-side digest before advancing.
        time.sleep(.12)
        send(hashlib.sha256(chunk).hexdigest() + base64.b64encode(chunk).decode('ascii'))
