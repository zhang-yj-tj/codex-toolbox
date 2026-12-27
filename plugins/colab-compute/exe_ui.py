"""Standalone native Colab login entry with an optional reserved interaction receipt."""
import argparse
import os
from pathlib import Path
from cowork.tk_host import BackgroundTk
import interaction_launcher
import native_ui

parser = argparse.ArgumentParser()
parser.add_argument('--home', type=Path)
parser.add_argument('--interaction-result', type=Path)
parser.add_argument('--interaction-id')
args = parser.parse_args()
if bool(args.interaction_result) != bool(args.interaction_id):
    parser.error('interaction result and ID must be paired')
home = args.home or Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'CodexToolbox' / 'colab-compute'
if args.interaction_result:
    interaction_launcher.validate_ui_result(args.interaction_result, args.interaction_id)

def report(value):
    if args.interaction_result:
        interaction_launcher.write_ui_result(args.interaction_result, args.interaction_id, value['state'], configured=value['configured'])

try:
    native_ui.launch(home, BackgroundTk, report)
except Exception:
    if args.interaction_result:
        try:
            interaction_launcher.write_ui_result(args.interaction_result, args.interaction_id, 'failed', error_code='WINDOW_UNAVAILABLE')
        except Exception:
            pass
    raise
