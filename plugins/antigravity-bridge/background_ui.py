"""Cooperative single-root GUI. Launch only through verified windows-cowork."""
from pathlib import Path
import argparse
import json
import sys

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cowork-root', required=True, type=Path)
    parser.add_argument('--home', type=Path)
    parser.add_argument('--shared-dir', type=Path)
    parser.add_argument('--purpose', choices=['login', 'management'], default='management')
    parser.add_argument('--interaction-result', type=Path)
    parser.add_argument('--interaction-id')
    args = parser.parse_args()
    if (args.interaction_result is None) != (args.interaction_id is None):
        parser.error('Provide both --interaction-result and --interaction-id')
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from bridge.login import InteractionResult
    from bridge.state import default_home
    result = InteractionResult(args.interaction_result, args.interaction_id) if args.interaction_result else None
    try:
        cowork = args.cowork_root.resolve(strict=True)
        manifest = json.loads((cowork / 'plugin.json').read_text(encoding='utf-8'))
        if manifest.get('name') != 'windows-cowork' or not (cowork / 'cowork/tk_host.py').is_file():
            raise ValueError('Use the independently verified installed windows-cowork package root')
        # The caller independently verifies installation/enabled status and
        # the pinned package digest before this identity check.
        sys.path.insert(0, str(cowork))
        from cowork.tk_host import BackgroundTk
        from bridge.ui import window
        window(args.home or default_home(), args.shared_dir, root_factory=BackgroundTk,
               purpose=args.purpose, interaction_result=result)
    except Exception:
        if result is not None:
            result.write('failed', error_code='UI_FAILED')
        raise

if __name__ == '__main__':
    main()
