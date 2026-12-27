"""Entry for Windows CoWork's cooperative native setup window."""
import argparse
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--cowork-root', type=Path, required=True)
parser.add_argument('--home', type=Path, required=True)
parser.add_argument('--interaction-result', type=Path)
parser.add_argument('--interaction-id')
args = parser.parse_args()
if bool(args.interaction_result) != bool(args.interaction_id):
    parser.error('interaction result and ID must be paired')
sys.path.insert(0, str(Path(__file__).resolve().parent))
import interaction_launcher
if args.interaction_result:
    interaction_launcher.validate_ui_result(args.interaction_result, args.interaction_id)
sys.path.insert(0, str(args.cowork_root.resolve(strict=True)))
from cowork.tk_host import BackgroundTk
import native_ui

def report(value):
    if args.interaction_result:
        interaction_launcher.write_ui_result(args.interaction_result, args.interaction_id,
                                             value['state'], configured=value['configured'])

try:
    native_ui.launch(args.home, BackgroundTk, report)
except Exception:
    if args.interaction_result:
        try:
            interaction_launcher.write_ui_result(args.interaction_result, args.interaction_id,
                                                 'failed', error_code='WINDOW_UNAVAILABLE')
        except Exception:
            pass
    raise
