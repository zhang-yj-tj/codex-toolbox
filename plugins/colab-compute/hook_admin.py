"""User-scope compatibility for clients that omit portable plugin hooks from hooks/list."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

# This standalone entry is independent of cache lifetimes. Its name binds its contents.
SOURCE = Path(__file__).parent / 'session_end.py'


def write_config(path, saved, body):
    if saved is None:
        with path.open('xb') as stream:
            stream.write(body)
        return
    backup = path.with_name(f'hooks.json.colab-{uuid.uuid4().hex}.bak')
    with backup.open('xb') as stream:
        stream.write(saved)
        stream.flush()
        os.fsync(stream.fileno())
    if backup.read_bytes() != saved:
        raise ValueError('HOOK_BACKUP_MISMATCH')
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix='.colab-hook-')
    try:
        with os.fdopen(handle, 'wb') as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        if path.read_bytes() != saved:
            raise ValueError('HOOK_CONCURRENT_EDIT')
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def manage(action, home, codex):
    """Never write trust settings. Only a byte-exact owned command can be removed."""
    if action not in ('status', 'install', 'remove', 'sync'):
        raise ValueError('UNKNOWN_HOOK_OPERATION')
    path = codex / 'hooks.json'
    if path.is_symlink() or codex.is_symlink():
        raise ValueError('HOOK_CONFIG_LINK')
    saved = path.read_bytes() if path.is_file() else None
    doc = json.loads(saved.decode('utf-8-sig')) if saved is not None else {}
    handlers = doc.setdefault('hooks', {}).setdefault('SessionEnd', [])
    if not isinstance(handlers, list):
        raise ValueError('UNRECOGNIZED_HOOK_CONFIG')
    source = SOURCE.read_bytes().replace(b'\r\n', b'\n')
    digest = hashlib.sha256(source).hexdigest()[:12]
    script = home / 'hooks' / f'session_end_017_{digest}.py'
    if script.is_symlink() or script.parent.is_symlink():
        raise ValueError('HOOK_TARGET_LINK')
    command = subprocess.list2cmdline([sys.executable, '-I', '-B', str(script)])
    entry = {'hooks': [{'type': 'command', 'command': command, 'timeout': 3,
                        'statusMessage': 'Colab 结束本聊天算力任务'}]}
    present = entry in handlers
    valid = script.is_file() and script.read_bytes() == source
    if action == 'status' or (action == 'sync' and not present):
        return {'registered': present, 'script_verified': valid, 'changed': False}
    if action == 'remove':
        if not present:
            return {'registered': False, 'changed': False}
        handlers.remove(entry)
    else:
        if any('session_end_017_' in str(row) and row != entry for row in handlers):
            raise ValueError('HOOK_ENTRY_CONFLICT')
        if not valid:
            script.parent.mkdir(parents=True, exist_ok=True)
            with script.open('xb') as stream:
                stream.write(source)
            if script.read_bytes() != source:
                raise ValueError('HOOK_SCRIPT_MISMATCH')
        if present:
            return {'registered': True, 'script_verified': True, 'changed': not valid}
        handlers.append(entry)
    body = json.dumps(doc, ensure_ascii=False, indent=2).encode('utf-8')
    write_config(path, saved, body)
    if path.read_bytes() != body:
        raise ValueError('HOOK_READBACK_MISMATCH')
    if action == 'remove' and valid and entry not in handlers:
        script.unlink(missing_ok=True)
    return {'registered': action != 'remove', 'changed': True}

