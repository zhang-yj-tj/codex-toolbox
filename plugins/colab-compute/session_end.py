# colab-compute 0.1.7: local SessionEnd compatibility command for portable packages.
import os, sys, json, hashlib, re
from pathlib import Path

def thread_folder(home, thread_id):
    return home / 'leases' / hashlib.sha256(thread_id.encode('utf-8')).hexdigest()


def end_session(home, event):
    # SessionEnd has a three-second command budget. Signal only this host's leases.
    ident = event.get('session_id')
    if event.get('hook_event_name') != 'SessionEnd' or not isinstance(ident, str) or not ident:
        return
    for lease in thread_folder(home, ident).glob('*.active'):
        if not re.fullmatch('[a-f0-9]{32}', lease.stem):
            continue
        try:
            lease.replace(lease.with_suffix('.ended'))
        except FileNotFoundError:
            continue

if __name__ == '__main__':
    home = Path(os.environ.get('COLAB_COMPUTE_HOME') or Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'CodexToolbox' / 'colab-compute')
    event = json.loads(sys.stdin.buffer.read(1024 * 1024).decode('utf-8'))
    end_session(home, event)
