# colab-compute 0.1.7: local SessionEnd compatibility command for portable packages.
import os, sys, json, hashlib, re
from pathlib import Path

def thread_folder(home, thread_id):
    return home / 'leases' / hashlib.sha256(thread_id.encode('utf-8')).hexdigest()


def end_session(home, event):
    # Signal all owned requests before any potentially slow network operation.
    ident = event.get('session_id')
    if event.get('hook_event_name') != 'SessionEnd' or not isinstance(ident, str) or not ident:
        return []
    folder = thread_folder(home, ident)
    for lease in folder.glob('*.active'):
        if not re.fullmatch('[a-f0-9]{32}', lease.stem):
            continue
        try:
            lease.replace(lease.with_suffix('.ended'))
        except FileNotFoundError:
            continue
    # Include previously interrupted teardown. The worker verifies the encrypted
    # request's host binding under its OS lease before inspecting the runtime.
    return [p.stem for p in folder.glob('*.ended') if re.fullmatch('[a-f0-9]{32}', p.stem)]

if __name__ == '__main__':
    home = Path(os.environ.get('COLAB_COMPUTE_HOME') or Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'CodexToolbox' / 'colab-compute')
    event = json.loads(sys.stdin.buffer.read(1024 * 1024).decode('utf-8'))
    if len(sys.argv) == 3 and sys.argv[1] == '--recover':
        sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
        import main
        main.session_end(event)
    else:
        end_session(home, event)
