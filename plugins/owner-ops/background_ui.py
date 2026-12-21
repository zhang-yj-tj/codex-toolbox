"""Cooperative single-root GUI. Launch only through verified windows-cowork."""
from pathlib import Path
import argparse
import json
import sys

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cowork-root', required=True, type=Path)
    parser.add_argument('--home', type=Path)
    parser.add_argument('--purpose', choices=['login'], default='login')
    parser.add_argument('--device')
    parser.add_argument('--interaction-result', type=Path)
    parser.add_argument('--interaction-id')
    args = parser.parse_args()
    if (args.interaction_result is None) != (args.interaction_id is None):
        parser.error('Provide both --interaction-result and --interaction-id')
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ownerops.state import default_home
    from ownerops.setup_ui import DEVICE_ID, InteractionResult, credential_window
    if args.device is not None and not DEVICE_ID.fullmatch(args.device):
        parser.error('Select a configured SSH device ID')
    home = args.home or default_home()
    result = InteractionResult(args.interaction_result, args.interaction_id, home, args.device) if args.interaction_result else None
    try:
        cowork = args.cowork_root.resolve(strict=True)
        manifest = json.loads((cowork / 'plugin.json').read_text(encoding='utf-8'))
        if manifest.get('name') != 'windows-cowork' or not (cowork / 'cowork/tk_host.py').is_file():
            raise ValueError('Use the independently verified installed windows-cowork package root')
        # The launcher independently verifies installation, enabled state and
        # the fixed controller package digest before creating this process.
        sys.path.insert(0, str(cowork))
        from cowork.tk_host import BackgroundTk
        credential_window(None, home, root_factory=BackgroundTk,
                          device=args.device, interaction_result=result)
    except Exception:
        if result is not None:
            result.write('failed', 'UI_FAILED')
        raise

if __name__ == '__main__':
    main()
