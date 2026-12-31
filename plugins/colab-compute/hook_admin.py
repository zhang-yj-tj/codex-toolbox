"""User-scope compatibility for clients that omit portable plugin hooks from hooks/list."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

SOURCE = Path(__file__).resolve().parent / 'session_end.py'
LEGACY_SHA = '90e4e1d7470434592539f15cc936b3b1b391f2fbda9f8dda833caa9a209b98ca'


def valid_entrypoint(path, source):
    return path.is_file() and not path.is_symlink() and path.read_bytes().replace(b'\r\n', b'\n') == source


def command_entry(script, *, legacy=False, package=None):
    args = [sys.executable, '-I', '-B', str(script)]
    if not legacy:
        args.extend(['--recover', str(package or SOURCE.parent)])
    return {'hooks': [{'type': 'command', 'command': subprocess.list2cmdline(args),
                       'timeout': 3, 'statusMessage': 'Colab 结束本聊天算力任务'}]}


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
    script = home / 'hooks' / f'session_end_010_{digest}.py'
    if script.is_symlink() or script.parent.is_symlink():
        raise ValueError('HOOK_TARGET_LINK')
    entry = command_entry(script)
    # Only migrate the exact shipped signal-only handler. Never copy its trust.
    previous = None
    if SOURCE.parent.name == '0.1.12' and valid_entrypoint(script, source):
        for version in ('0.1.10', '0.1.11'):
            prior = SOURCE.parent.with_name(version)
            old = command_entry(script, package=prior)
            # Native updates may remove the old package before synchronization.
            # Match the full old command plus the standalone script, never import it.
            prior_file = prior / 'session_end.py'
            if (old in handlers and not prior.is_symlink() and not prior_file.is_symlink()
                    and (not prior_file.exists() or valid_entrypoint(prior_file, source))):
                previous = old
    for candidate in (home / 'hooks').glob('session_end_017_*.py'):
        old = command_entry(candidate, legacy=True)
        if (old in handlers and candidate.name == f'session_end_017_{LEGACY_SHA[:12]}.py'
                and not candidate.is_symlink() and hashlib.sha256(candidate.read_bytes()).hexdigest() == LEGACY_SHA):
            previous = old
    present = entry in handlers
    valid = script.is_file() and script.read_bytes() == source
    if action == 'status' or (action == 'sync' and not present and not previous):
        return {'registered': present, 'script_verified': valid, 'legacy_signal_only': bool(previous), 'changed': False}
    if action == 'remove':
        if not present:
            return {'registered': False, 'changed': False}
        handlers.remove(entry)
    else:
        if any('session_end_01' in str(row) and row not in (entry, previous) for row in handlers):
            raise ValueError('HOOK_ENTRY_CONFLICT')
        if not valid:
            script.parent.mkdir(parents=True, exist_ok=True)
            with script.open('xb') as stream:
                stream.write(source)
            if script.read_bytes() != source:
                raise ValueError('HOOK_SCRIPT_MISMATCH')
        if present:
            return {'registered': True, 'script_verified': True, 'changed': not valid}
        if previous:
            handlers[handlers.index(previous)] = entry
        else:
            handlers.append(entry)
    body = json.dumps(doc, ensure_ascii=False, indent=2).encode('utf-8')
    write_config(path, saved, body)
    if path.read_bytes() != body:
        raise ValueError('HOOK_READBACK_MISMATCH')
    if action == 'remove' and valid and entry not in handlers:
        script.unlink(missing_ok=True)
    return {'registered': action != 'remove', 'changed': True}

