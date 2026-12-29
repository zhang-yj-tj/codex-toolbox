"""Cooperative single-root GUI. Launch only through verified windows-cowork."""
from pathlib import Path
import argparse
import json
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cowork-root', required=True, type=Path)
    parser.add_argument('--credential-file', type=Path)
    parser.add_argument('--interaction-result', type=Path)
    parser.add_argument('--interaction-id')
    args = parser.parse_args(argv)
    if bool(args.interaction_result) != bool(args.interaction_id):
        parser.error('--interaction-result and --interaction-id must be supplied together')
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from credentials import CredentialSetupCancelled, CredentialSetupError, credential_store, setup

    if args.interaction_result:
        from interaction_launcher import validate_ui_result, write_ui_result
        try:
            validate_ui_result(args.interaction_result, args.interaction_id)
        except Exception:
            return 1

    terminal = None

    def report(value):
        nonlocal terminal
        if args.interaction_result:
            write_ui_result(args.interaction_result, args.interaction_id, value['state'],
                            error_code=value.get('error_code'), configured=value['configured'])
        elif value['state'] != 'shown':
            print(json.dumps(value, ensure_ascii=True))
        if value['state'] != 'shown':
            terminal = value

    try:
        cowork = args.cowork_root.resolve(strict=True)
        manifest = json.loads((cowork / 'plugin.json').read_text(encoding='utf-8'))
        if manifest.get('name') != 'windows-cowork' or not (cowork / 'cowork/tk_host.py').is_file():
            raise ValueError('Use the independently verified installed windows-cowork package root')
        # This identity check is not authentication: the caller must first verify
        # actual installation/enabled status and the pinned package content digest.
        sys.path.insert(0, str(cowork))
        from cowork.tk_host import BackgroundTk
        setup(credential_store(args), root_factory=BackgroundTk, on_state=report)
    except CredentialSetupCancelled:
        result = {'state': 'cancelled', 'configured': False}
    except CredentialSetupError as exc:
        result = {'state': 'failed', 'configured': False, 'error_code': exc.code}
    except Exception:
        result = {'state': 'failed', 'configured': False, 'error_code': 'WINDOW_UNAVAILABLE'}
    else:
        result = {'state': 'completed', 'configured': True}
    if terminal is None:
        try:
            report(result)
        except Exception:
            return 1
    else:
        result = terminal
    return 0 if result['state'] == 'completed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
