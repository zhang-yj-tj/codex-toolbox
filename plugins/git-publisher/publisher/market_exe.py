"""Strict inspection for specifically reviewed PyInstaller marketplace executables.

Exact pins are reviewed release artifacts, not publisher authentication. Reject
any unfamiliar image before decoding its archive; this also bounds marshal input.
"""
import hashlib
import io
import marshal
import re
import struct
import zipfile
import zlib

PINS = {'plugins/colab-compute/colab-login.exe': 'd871e01838075719c0e275b622c5f63d8709bfd4a11d90988045ae7e3cdb589e'}
MAX_IMAGE = 32 * 1024 * 1024
MAX_ENTRY = 64 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
MAX_ENTRIES = 5000
MAGIC = b'MEI\014\013\012\013\016'
COOKIE = struct.Struct('!8sIIII64s')
TOC = struct.Struct('!IIIIBc')
STRONG = re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----|\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[A-Z0-9]{16}|xox[baprs]-[A-Za-z0-9-]{12,})\b')


def _inflate(data, expected=None):
    obj = zlib.decompressobj()
    result = obj.decompress(data, MAX_ENTRY + 1)
    if len(result) > MAX_ENTRY or not obj.eof or obj.unused_data or obj.unconsumed_tail:
        raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
    if expected is not None and len(result) != expected:
        raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
    return result


def inspect(data, path, secrets):
    pin = PINS.get(path)
    if not pin or len(data) > MAX_IMAGE or hashlib.sha256(data).hexdigest() != pin:
        raise ValueError('MARKETPLACE_EXE_REVIEW_REQUIRED: ' + path)
    known = []
    for secret in secrets:
        if len(secret) >= 4:
            known.append(secret.encode('utf-8') if isinstance(secret, str) else bytes(secret))
            if isinstance(secret, str):
                known.append(secret.encode('utf-16le'))
    count = total = 0
    def check(name, body):
        nonlocal count,total
        count += 1; total += len(body)
        if count > MAX_ENTRIES or total > MAX_TOTAL or len(body) > MAX_ENTRY:
            raise ValueError('MARKETPLACE_EXE_ARCHIVE_LIMIT')
        lower = name.lower().replace('\\\\', '/')
        if lower.endswith(('.dpapi', '.sqlite', '.sqlite3', '.pem', '.p12', '.pfx')):
            raise ValueError('MARKETPLACE_EXE_SENSITIVE_MEMBER: ' + path)
        if any(secret in body for secret in known) or STRONG.search(body):
            raise ValueError('MARKETPLACE_EXE_SECRET_FOUND: ' + path)
    check(path, data)
    pos = data.rfind(MAGIC)
    if pos < 0 or pos + COOKIE.size > len(data):
        raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
    magic, length, toc_offset, toc_length, pyversion, library = COOKIE.unpack_from(data, pos)
    end = pos + COOKIE.size; start = end - length
    if start < 0 or toc_offset < 0 or toc_length <= 0 or start + toc_offset + toc_length > pos or not library.strip(b'\0'):
        raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
    cursor = start + toc_offset; limit = cursor + toc_length; names=set(); nested_count=0
    while cursor < limit:
        if cursor + TOC.size > limit:
            raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
        size, offset, packed, unpacked, compressed, kind = TOC.unpack_from(data, cursor)
        if size < TOC.size + 1 or cursor + size > limit or compressed not in (0, 1):
            raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
        name = data[cursor + TOC.size:cursor + size].rstrip(b'\0').decode('utf-8')
        cursor += size
        if not name or name in names or start + offset + packed > start + toc_offset:
            raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
        names.add(name)
        body = data[start + offset:start + offset + packed]
        body = _inflate(body, unpacked) if compressed else body
        if len(body) != unpacked:
            raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
        check(name, body)
        if kind == b'z':
            nested_count += 1
            if len(body) < 12 or body[:4] != b'PYZ\0':
                raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
            offset = struct.unpack_from('!i', body, 8)[0]
            if offset < 12 or offset >= len(body):
                raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
            toc = dict(marshal.loads(body[offset:]))
            if len(toc) > MAX_ENTRIES:
                raise ValueError('MARKETPLACE_EXE_ARCHIVE_LIMIT')
            for sub, item in toc.items():
                typ, begin, length = item
                if not isinstance(sub, str) or typ not in (0,1,3) or begin < 12 or length < 0 or begin + length > offset:
                    raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
                if typ != 3:
                    check(name + '/' + sub, _inflate(body[begin:begin + length]))
        elif name.lower().endswith('.zip'):
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                for item in archive.infolist():
                    if item.is_dir(): continue
                    if item.file_size > MAX_ENTRY or item.compress_size > MAX_ENTRY or item.filename.startswith(('/', '\\\\')) or '..' in item.filename.replace('\\\\', '/').split('/'):
                        raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
                    check(name + '/' + item.filename, archive.read(item))
    if cursor != limit or nested_count != 1 or 'exe_ui' not in names:
        raise ValueError('MARKETPLACE_EXE_ARCHIVE_INVALID')
    return {'members_checked': count, 'bytes_checked': total}
