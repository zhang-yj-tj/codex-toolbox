"""Double-click visual login/settings, JSON CLI and independent stdio MCP."""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys

sys.dont_write_bytecode = True
from bridge import VERSION
from bridge.engine import Engine, worker_runtime
from bridge.cli import clean, quota_policy
from bridge.login import probe_account
from bridge.state import default_home


def tools():
    text = {'type': 'string'}
    boolean = {'type': 'boolean'}
    strings = {'type': 'array', 'items': text, 'maxItems': 200}
    def tool(name, description, props=None, required=None, read=False):
        return {'name': name, 'description': description, 'inputSchema': {'type': 'object', 'properties': props or {}, 'required': required or [], 'additionalProperties': False},
                'annotations': {'readOnlyHint': read, 'idempotentHint': True, 'destructiveHint': False, 'openWorldHint': not read}}
    task = {'task_id': text}
    launch = {**task, 'request_id': text, 'model': text, 'context': {'type': 'string', 'enum': ['auto', 'reuse', 'new']},
              'feedback': text, 'assessment': {'type': 'string', 'enum': ['improved', 'unchanged', 'regressed', 'blocked', 'satisfied']},
              'observation': text, 'commands': strings, 'mcp_tools': strings}
    return [
        tool('health', 'Read local bridge/CLI availability without login prompts or model calls.', read=True),
        tool('wait_for_availability', 'Wait up to 15 seconds for this bridge state lock or an original task state lock. Does not call a model or replay a turn; lock availability is not task completion. Continue waiting then inspect the original task.', {'task_id':text,'wait_ms':{'type':'integer','minimum':1,'maximum':15000}},read=True),
        tool('account_status', 'Read official agy login status, without exposing the account email or cached credentials.', read=True),
        tool('setup', 'On explicit installation/setup: create the shared folder and check official authentication. Reuse an existing login or show the nonactivating login interface.', {'shared_dir': text, 'request_id': text}),
        tool('login', 'Reuse confirmed official authentication or show the nonactivating login interface; only the user clicking Login starts official OAuth. Never request a password/token in chat.', {'request_id': text}),
        tool('quota', 'Only when the user explicitly asks about quota, read the official model-group limits and windows using agy usage --json. Report actual values and available reset times in the answer. Unknown stays unknown. This query does not call a model. Routine collaboration needs no quota query or footer; actual CLI exhaustion stops the affected task.', {'model': text}, read=True),
        tool('plugins', 'Read installed AGY plugins, or perform an explicitly requested install/uninstall/enable/disable using the native CLI. Reuse request_id; uncertain writes are never replayed.',
             {'action': {'type': 'string', 'enum': ['list', 'install', 'uninstall', 'enable', 'disable']}, 'target': text, 'request_id': text}, ['action']),
        tool('create_task', 'Stage authorized inputs in a shared handoff and preserve the verbatim user request. For work that only needs the supplied text/context and a direct written response, explicitly set text_only=true (no files or later command/MCP grants). The default retains the file handoff, even without attachments. Text-only mode does not hide tools from the model. No model call. Stable request_id/session_id deduplicates retries; do not copy credentials or reference original input paths from AGY.',
             {'original_request': text, 'objective': text, 'request_id': text, 'session_id': text, 'files': strings,
              'plugins': strings, 'text_only': {'type': 'boolean', 'default': False}}, ['original_request', 'objective', 'request_id', 'session_id']),
        tool('start_task', 'Execute one bounded turn. Continuation: EITHER pass inline assessment+observation OR assess_task first then omit both fields. Text-only tasks do not accept commands or mcp_tools. Other commands are full literal command lines, including arguments/quotes (not executable prefixes), escaped and anchored; no wildcard. Inspect task_status before retrying.', launch, ['task_id', 'request_id']),
        tool('continue_task', 'Inspect output, then EITHER give assessment+observation here OR, if assess_task already recorded them, OMIT both fields. Include concise feedback. Only non-text-only tasks accept full exact authorized command/MCP grants. Two no-progress rounds hard-stop; never reset through new task/context.', launch, ['task_id', 'request_id', 'feedback']),
        tool('task_status', 'Read progress, continuation next_action and assessment_turn, recorded sanitized command requests, capability_status and actual per-turn artifact paths. A failed, timed-out or cancelled turn can still require assessment; it cannot be restarted. For MCP_HEADLESS_AUTHORIZATION_UNAVAILABLE this receipt contains no exact MCP authorization request: observed_failed_tools are observations, not grants. Do not infer MCP server/tool or retry the denied call. Empty response with needs_capability can still contain usable artifacts; inspect existing files and assess if required. verification_incomplete signals the output has not been fully verified. No prompt is sent.', task, ['task_id'], True),
        tool('assess_task', 'Record concrete evidence for the current completed or failed turn identified by task_status continuation.assessment_turn. Two consecutive no-improvement turns hard-stop; assessments of halted tasks never restart them. Do not invent improvement or rewrite prior evidence.',
             {**task, 'assessment': launch['assessment'], 'observation': text}, ['task_id', 'assessment', 'observation']),
        tool('cancel_task', 'Stop only this bridge-owned task and its CLI process tree; preserve artifacts and other AGY sessions.', task, ['task_id']),
        tool('set_session_enabled', 'Pause or resume CLI calls for this session on the user instruction. Enabling only permits calls; it never selects tasks or starts them.',
             {'session_id': text, 'enabled': boolean, 'user_instruction': text}, ['session_id', 'enabled', 'user_instruction'])]


def validate(name, args):
    definitions = {item['name']: item['inputSchema'] for item in tools()}
    if name not in definitions or not isinstance(args, dict):
        raise ValueError('Unknown tool or invalid arguments')
    spec = definitions[name]
    if set(args) - set(spec['properties']) or set(spec['required']) - set(args):
        raise ValueError('Unexpected or missing arguments')
    for key, value in args.items():
        field = spec['properties'][key]
        if field['type'] == 'string' and (not isinstance(value, str) or not value.strip() or len(value) > 128000):
            raise ValueError('Use bounded nonempty text')
        if field['type'] == 'boolean' and type(value) is not bool:
            raise ValueError('Use boolean values')
        if field['type'] == 'integer' and (type(value) is not int or not field.get('minimum',1)<=value<=field.get('maximum',15000)):
            raise ValueError('Use a bounded integer')
        if field['type'] == 'array' and (not isinstance(value, list) or len(value) > 200 or any(not isinstance(v, str) or not v or len(v) > (16384 if key=='commands' else 4000) for v in value)):
            raise ValueError('Use a bounded list of paths/names')
        if 'enum' in field and value not in field['enum']:
            raise ValueError('Unsupported argument value')


def open_window(home, start_login=False, *, account=None, request_id=None):
    # A hidden console does not prevent a normal Tk root from taking focus.
    # The caller uses the verified cooperative entry through windows-cowork.
    account = account or {'state': 'unknown', 'signed_in': None, 'cli_available': True}
    # Only an explicit login request may show a status window after a failed probe.
    if not start_login and account['cli_available'] and account['signed_in'] is None:
        result = {'state': 'authentication_unknown', 'error_code': 'AUTH_STATUS_UNAVAILABLE',
                  'account_state': account['state'], 'signed_in': None, 'cli_available': True,
                  'window_requested': False, 'window_opened': False}
        if request_id is not None:
            result['request_id'] = request_id
        return result
    state = 'ready' if account['signed_in'] is True else 'cli_unavailable' if not account['cli_available'] else 'interaction_required'
    result = {'window_requested': state == 'interaction_required', 'window_opened': False,
            'state': state, 'account_state': account['state'], 'signed_in': account['signed_in'],
            'cli_available': account['cli_available'], 'launch_mode': 'background_tk', 'purpose': 'login',
            'entry': str(Path(__file__).resolve().with_name('background_ui.py')),
            'home': str(Path(home).resolve()),
            'login_requested': bool(start_login),
            'manual_entry': str(Path(__file__).resolve()), 'manual_args': ['--home', str(Path(home).resolve()), '--purpose', 'login'],
            'notice': 'Use the verified windows-cowork launch_app entry; click 登录反重力 in the window for official OAuth. Without a safe GUI adapter provide the manual entry.'}
    if request_id is not None:
        result['request_id'] = request_id
    if state == 'ready':
        result['notice'] = 'Official authentication confirmed. The current account is ready to reuse.'
    elif state == 'cli_unavailable':
        result['notice'] = 'Install the official Antigravity CLI, then reopen the login interface.'
    elif state == 'interaction_required':
        # Load the owning package explicitly; other plugin copies may coexist
        # in one test/interpreter and must never select another package's UI.
        import importlib.util
        spec = importlib.util.spec_from_file_location('agy_owned_login_launcher',
                    Path(__file__).resolve().with_name('interaction_launcher.py'))
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)
        result.update(launcher.launch(purpose='login', home=home, request_id=request_id))
        if result.get('error_code') == 'INTERACTION_STATE_BUSY':
            result.pop('manual_entry', None)
            result.pop('manual_args', None)
            result['notice'] = 'Login interaction state is busy; check the existing interaction before requesting another window.'
    return result


def dispatch(home, name, args):
    validate(name, args)
    if name == 'wait_for_availability':
        from bridge.state import wait_available
        return wait_available(home,**args)
    engine = Engine(home)
    if name == 'health':
        assets = worker_runtime()
        return {'plugin': 'antigravity-bridge', 'version': VERSION, 'cli_available': bool(engine.runner.command),
                'worker_runtime': assets, 'launch_available': assets['available'] and bool(engine.runner.command),
                'shared_dir': str(engine.shared), 'runtime_dependencies': 'Python 3.11+ standard library; official agy CLI',
                'transport': 'official stream-json', 'installed': 'Health does not imply native Codex registration/tool loading'}
    if name == 'account_status':
        return engine.runner.auth()
    if name == 'setup':
        configured = engine.setup(args.get('shared_dir'))
        return {**configured, **open_window(engine.home, account=probe_account(engine.runner), request_id=args.get('request_id'))}
    if name == 'login':
        return open_window(engine.home, True, account=probe_account(engine.runner), request_id=args.get('request_id'))
    if name == 'quota':
        return quota_policy(engine.runner.quota(), args.get('model'))
    if name == 'plugins':
        return engine.plugin_operation(**args)
    if name == 'create_task':
        return engine.create(**args)
    if name in {'start_task', 'continue_task'}:
        try:
            return engine.launch(**args)
        except ValueError as error:
            if not str(error).startswith('LOGIN_REQUIRED:'):
                raise
            account = probe_account(engine.runner)
            if account['signed_in'] is None:
                return {'state':'authentication_unknown','error_code':'AUTH_STATUS_UNAVAILABLE',
                        'window_requested':False,'window_opened':False,'task_id':args['task_id'],'task_started':False}
            return {**open_window(engine.home, True, account=account),
                    'task_id': args['task_id'], 'task_started': False,
                    'next_action': 'Complete official login, then continue the same task with its original request_id; no task was replayed.'}
    if name == 'assess_task':
        return engine.assess(**args)
    if name == 'cancel_task':
        return engine.cancel(**args)
    if name == 'set_session_enabled':
        return engine.set_session_enabled(**args)
    return engine.status(**args)


def serve(home):
    initialized = False
    while True:
        raw = sys.stdin.buffer.readline(1024 * 1024 + 1)
        if not raw:
            return
        ident = None
        try:
            if len(raw) > 1024 * 1024:
                raise ValueError('Request too large')
            request = json.loads(raw)
            if not isinstance(request, dict) or request.get('jsonrpc') != '2.0':
                raise ValueError('Invalid JSON-RPC envelope')
            ident = request.get('id')
            if ident is None:
                continue
            method = request.get('method')
            if method == 'initialize':
                initialized = True
                version = request.get('params', {}).get('protocolVersion')
                value = {'protocolVersion': version if version in {'2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25'} else '2025-11-25',
                         'capabilities': {'tools': {}}, 'serverInfo': {'name': 'antigravity-bridge', 'version': VERSION}}
            elif not initialized:
                raise ValueError('Initialize first')
            elif method == 'tools/list':
                value = {'tools': tools()}
            elif method == 'ping':
                value = {}
            elif method == 'tools/call':
                params = request.get('params', {})
                try:
                    result = dispatch(home, params.get('name'), params.get('arguments', {}))
                    value = {'content': [{'type': 'text', 'text': json.dumps(result, ensure_ascii=False)}]}
                except (ValueError, OSError) as error:
                    value = {'isError': True, 'content': [{'type': 'text', 'text': clean(str(error))[:2000]}]}
            else:
                raise ValueError('Unsupported MCP method')
            print(json.dumps({'jsonrpc': '2.0', 'id': ident, 'result': value}, ensure_ascii=False), flush=True)
        except (ValueError, KeyError, TypeError) as error:
            print(json.dumps({'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32602, 'message': clean(str(error))[:1000]}}), flush=True)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=default_home())
    parser.add_argument('--shared-dir', type=Path)
    parser.add_argument('--stdio', action='store_true')
    parser.add_argument('--request', type=Path)
    parser.add_argument('--request-stdin', action='store_true')
    parser.add_argument('--worker')
    parser.add_argument('--worker-turn', type=int)
    parser.add_argument('--gui', action='store_true')
    parser.add_argument('--login-now', action='store_true')
    parser.add_argument('--purpose', choices=['login', 'management'], default='management')
    parser.add_argument('command', nargs='?', choices=['health', 'setup'])
    args = parser.parse_args()
    if args.stdio:
        return serve(args.home)
    if args.worker:
        if args.worker_turn is None or args.worker_turn < 1:
            raise ValueError('WORKER_TURN_REQUIRED: preserve existing task state')
        return Engine(args.home).run_worker(args.worker, args.worker_turn)
    if args.request or args.request_stdin:
        raw = sys.stdin.buffer.read(1024 * 1024 + 1) if args.request_stdin else args.request.read_bytes()
        if len(raw) > 1024 * 1024:
            raise ValueError('Request too large')
        value = json.loads(raw)
        print(json.dumps(dispatch(args.home, value['name'], value.get('arguments', {})), ensure_ascii=False))
    elif args.command == 'health':
        print(json.dumps(dispatch(args.home, 'health', {}), ensure_ascii=False))
    elif args.command == 'setup' and not args.gui:
        print(json.dumps(dispatch(args.home, 'setup', {'shared_dir': str(args.shared_dir)} if args.shared_dir else {}), ensure_ascii=False))
    else:
        from bridge.ui import window
        return window(args.home, args.shared_dir, args.login_now, purpose=args.purpose)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        if isinstance(error, ImportError) and getattr(error, 'name', '') in {'tkinter', '_tkinter'}:
            message = '缺少 Python Tcl/Tk：请使用 Python 安装器的 Modify 安装 Tcl/Tk and IDLE，再双击 main.py。'
        else:
            message = clean(str(error)) if isinstance(error, (ValueError, OSError)) else 'Bridge startup failed; check the official CLI and local configuration'
        if len(sys.argv) == 1:
            try:
                from tkinter import messagebox
                messagebox.showerror('反重力协作插件', message)
            except Exception:
                print(message, file=sys.stderr)
                if sys.stdin and sys.stdin.isatty():
                    try:
                        input('按 Enter 关闭窗口。')
                    except EOFError:
                        pass
        else:
            print(json.dumps({'ok': False, 'error': message}), file=sys.stderr)
        raise SystemExit(1)
