"""Read back official authentication and run only a user-started OAuth attempt."""
from pathlib import Path
import importlib.util
import json
import re


def probe_account(runner):
    if not runner.command:
        return {'state': 'cli_unavailable', 'signed_in': None, 'cli_available': False,
                'error_code': 'AGY_NOT_FOUND'}
    try:
        auth = runner.auth()
    except (ValueError, OSError):
        return {'state': 'unknown', 'signed_in': None, 'cli_available': True,
                'error_code': 'AUTH_STATUS_UNAVAILABLE'}
    if auth.get('signed_in') is True:
        return {'state': 'signed_in', 'signed_in': True, 'cli_available': True}
    if auth.get('state_known', True) and auth.get('signed_in') is False:
        return {'state': 'signed_out', 'signed_in': False, 'cli_available': True}
    return {'state': 'unknown', 'signed_in': None, 'cli_available': True,
            'error_code': 'AUTH_STATUS_UNAVAILABLE'}


def attempt_login(runner, cancelled, timeout=240):
    before = probe_account(runner)
    if before['signed_in'] is True:
        return {**before, 'reused': True}
    if before['state'] != 'signed_out':
        return before
    if cancelled():
        return {**before, 'error_code': 'LOGIN_CANCELLED'}
    error_code = None
    try:
        result = runner.login(cancelled=cancelled, timeout=timeout)
        if result['exit_code'] != 0:
            error_code = 'LOGIN_FAILED'
    except (OSError, ValueError) as error:
        message = str(error)
        if message.startswith('CANCELLED:'):
            error_code = 'LOGIN_CANCELLED'
        elif message.startswith('LOGIN_TIMEOUT:'):
            error_code = 'LOGIN_TIMEOUT'
        else:
            error_code = 'LOGIN_FAILED'
    # OAuth can complete at the same time as cancellation or a lost CLI
    # response. Only the fresh official account-status read can confirm it.
    after = probe_account(runner)
    if after['signed_in'] is True:
        return {**after, 'reused': False}
    return {**after, 'error_code': error_code or after.get('error_code') or 'LOGIN_NOT_CONFIRMED'}


RESULT_ERRORS = {
    'AGY_NOT_FOUND', 'AUTH_STATUS_UNAVAILABLE', 'LOGIN_CANCELLED', 'LOGIN_TIMEOUT',
    'LOGIN_FAILED', 'LOGIN_NOT_CONFIRMED', 'UI_FAILED',
}


class InteractionResult:
    """Optional caller-owned private feedback file; only fixed public fields."""

    def __init__(self, path, interaction_id):
        if not re.fullmatch(r'[a-f0-9]{32}', interaction_id or ''):
            raise ValueError('Use a new absolute interaction-result file in a verified private directory')
        # Several sibling plugins carry the same launcher implementation. Its
        # package-local manifest determines which receipt fields are valid.
        entry = Path(__file__).resolve().parents[1] / 'interaction_launcher.py'
        spec = importlib.util.spec_from_file_location('agy_login_receipt', entry)
        self.launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.launcher)
        self.path = self.launcher.validate_ui_result(path, interaction_id)
        if self.path.exists():
            raise ValueError('Interaction result must be new')
        self.interaction_id = interaction_id
        self.state = None

    def write(self, state, signed_in=None, error_code=None):
        if self.state in {'completed', 'cancelled', 'failed'}:
            return
        if state not in {'shown', 'completed', 'cancelled', 'failed'} or (state == 'completed' and signed_in is not True):
            raise ValueError('Invalid interaction state')
        if signed_in is not None and type(signed_in) is not bool:
            raise ValueError('Invalid signed-in state')
        if error_code is not None and error_code not in RESULT_ERRORS:
            raise ValueError('Invalid interaction error code')
        self.launcher.validate_ui_result(self.path, self.interaction_id)
        if self.state is None:
            if self.path.exists():
                raise ValueError('Interaction result was replaced')
        else:
            previous = json.loads(self.path.read_text(encoding='utf-8'))
            if previous.get('interaction_id') != self.interaction_id or previous.get('state') != self.state:
                raise ValueError('Interaction result was replaced')
        self.launcher.write_ui_result(self.path, self.interaction_id, state, error_code=error_code,
                                      signed_in=signed_in is True)
        self.state = state
