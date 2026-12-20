"""Cooperative single-root GUI. Launch only through verified windows-cowork."""
from pathlib import Path
import argparse
import json
import sys

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cowork-root', required=True, type=Path)
    parser.add_argument('--credential-file', type=Path)
    args = parser.parse_args()
    cowork = args.cowork_root.resolve(strict=True)
    manifest = json.loads((cowork / 'plugin.json').read_text(encoding='utf-8'))
    if manifest.get('name') != 'windows-cowork' or not (cowork / 'cowork/tk_host.py').is_file():
        raise ValueError('Use the independently verified installed windows-cowork package root')
    # This identity check is not authentication: the caller must first verify
    # actual installation/enabled status and the pinned package content digest.
    sys.path.insert(0, str(cowork))
    from cowork.tk_host import BackgroundTk
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from main import Store, setup, prompt_password
    setup(Store(args.credential_file) if args.credential_file else __import__("main").credential_store(args), prompt=lambda: prompt_password(root_factory=BackgroundTk))

if __name__ == '__main__':
    main()
