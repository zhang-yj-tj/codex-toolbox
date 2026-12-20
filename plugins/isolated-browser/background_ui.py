"""Cooperative single-root GUI. Launch only through verified windows-cowork."""
from pathlib import Path
import argparse
import json
import sys

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cowork-root', required=True, type=Path)
    parser.add_argument('--home', type=Path)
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
    from browserkit.state import home_default as default_home
    args.home = args.home or default_home()
    from browserkit.ui import window
    window(args.home, root_factory=BackgroundTk)

if __name__ == '__main__':
    main()
