"""Private SSH credential setup, with an optional cooperative single-root UI."""
from pathlib import Path
import importlib.util
import json
import queue
import re
import sys
import threading

from . import runtime, transport
from .state import DPAPIUnavailable, Store, lock, profile


DEVICE_ID = re.compile(r'[a-z][a-z0-9-]{0,63}\Z')
ERROR_MESSAGES = {
    'PRIVATE_INVENTORY_REQUIRED': '请先在管理窗口导入本机私有设备清单。',
    'RUNTIME_REQUIRED': '请先通过管理窗口准备并核验离线 SSH 环境。',
    'DPAPI_UNAVAILABLE': '当前 Windows 用户环境无法使用 DPAPI。请通过原用户环境恢复，保留已保存的凭据。',
    'AUTHENTICATION_REJECTED': '设备拒绝了本次认证。请核对用户名、密码或私钥口令后重试。',
    'AUTHENTICATION_CHECK_UNAVAILABLE': '暂时无法完成设备身份或认证检查。请核对网络与已有主机信任记录。',
    'CREDENTIAL_LOAD_FAILED': '无法读取当前凭据。请先排查本机凭据文件。',
    'CREDENTIAL_SAVE_FAILED': '未能加密保存凭据，可以检查本机状态后重试。',
    'COMMIT_OUTCOME_UNKNOWN': '保存后的状态无法确认。请关闭窗口并核对原凭据后再继续。',
    'CANCELLED': '本次验证已取消，已保存凭据保留。',
}


def ssh_devices(inventory):
    nodes = {key: value for key, value in inventory['devices'].items() if 'host' in value}
    if any(not isinstance(node.get('credential_ref'), str) or not DEVICE_ID.fullmatch(node['credential_ref'])
           for node in nodes.values()):
        raise ValueError('PRIVATE_INVENTORY_REQUIRED: missing or invalid SSH credential reference')
    return nodes


def usable_saved_credential(value, node):
    if not isinstance(value, dict):
        return False
    username = value.get('username', node.get('username'))
    return isinstance(username, str) and bool(username) and any(
        isinstance(value.get(key), str) and bool(value[key]) for key in ('password', 'key_path'))


def login_status(home, device=None):
    """Check only the relevant saved credentials and local prerequisites."""
    if device is not None and (not isinstance(device, str) or not DEVICE_ID.fullmatch(device)):
        raise ValueError('Select a configured SSH device ID')
    try:
        inventory = profile(home)
        nodes = ssh_devices(inventory)
    except (OSError, ValueError, KeyError, TypeError):
        return {'state': 'private_inventory_required', 'error_code': 'PRIVATE_INVENTORY_REQUIRED',
                'window_opened': False, 'window_requested': False, 'configured': False}
    if device is not None and device not in nodes:
        raise ValueError('Select a configured SSH device ID')
    if not nodes:
        return {'state': 'private_inventory_required', 'error_code': 'PRIVATE_INVENTORY_REQUIRED',
                'window_opened': False, 'window_requested': False, 'configured': False}
    if not runtime.status(home)['prepared']:
        return {'state': 'runtime_required', 'error_code': 'RUNTIME_REQUIRED',
                'window_opened': False, 'window_requested': False, 'configured': False}
    store = Store(home)
    for key in [device] if device else nodes:
        try:
            saved = store.load(nodes[key]['credential_ref'])
        except DPAPIUnavailable:
            raise
        except (OSError, ValueError, TypeError):
            return {'state': 'credential_readback_unavailable', 'error_code': 'CREDENTIAL_LOAD_FAILED',
                    'window_opened': False, 'window_requested': False, 'configured': False, 'device': key}
        if not saved:
            if saved is not None and not isinstance(saved, dict):
                return {'state': 'credential_readback_unavailable', 'error_code': 'CREDENTIAL_LOAD_FAILED',
                        'window_opened': False, 'window_requested': False, 'configured': False, 'device': key}
            result = {'state': 'interaction_required', 'configured': False, 'window_requested': True, 'window_opened': False}
            result['device' if device else 'suggested_device'] = key
            return result
        if not usable_saved_credential(saved, nodes[key]):
            return {'state': 'credential_readback_unavailable', 'error_code': 'CREDENTIAL_LOAD_FAILED',
                    'window_opened': False, 'window_requested': False, 'configured': False, 'device': key}
    result = {'state': 'ready', 'configured': True, 'window_requested': False,
              'window_opened': False, 'credential_source': 'existing encrypted store', 'live_authenticated': False}
    if device is not None:
        result['device'] = device
    return result


def load_verified_runtime(home):
    """Use the already prepared offline runtime in the existing GUI process."""
    if not runtime.status(home)['prepared'] or sys.version_info[:2] != (3, 12):
        raise ValueError('RUNTIME_REQUIRED')
    site_packages = str((runtime.location(home) / 'venv/Lib/site-packages').resolve())
    if site_packages not in sys.path:
        sys.path.insert(0, site_packages)


class CredentialAttempt:
    def __init__(self):
        self.guard = threading.Lock()
        self.cancelled = False
        self.committing = False

    def cancel(self):
        with self.guard:
            if self.committing:
                return False
            self.cancelled = True
            return True

    def run(self, home, inventory, store, selected, candidate, baseline):
        ref = inventory['devices'][selected]['credential_ref']

        class Candidate:
            def load(self, target):
                return candidate if target == ref else store.load(target)

        if self.cancelled:
            return 'CANCELLED'
        try:
            with transport.ssh(inventory, Candidate(), selected):
                pass
        except DPAPIUnavailable:
            return 'DPAPI_UNAVAILABLE'
        except Exception as error:
            if self.cancelled:
                return 'CANCELLED'
            if str(error).startswith('AUTHENTICATION_FAILED:'):
                return 'AUTHENTICATION_REJECTED'
            return 'AUTHENTICATION_CHECK_UNAVAILABLE'

        try:
            with lock(home):
                if profile(home) != inventory:
                    return 'CREDENTIAL_LOAD_FAILED'
                existing = store.load(ref)
                if existing != baseline:
                    return 'CREDENTIAL_LOAD_FAILED'
                with self.guard:
                    if self.cancelled:
                        return 'CANCELLED'
                    self.committing = True
                try:
                    store.save(ref, candidate)
                except DPAPIUnavailable:
                    return 'DPAPI_UNAVAILABLE'
                except (OSError, ValueError):
                    try:
                        actual = store.load(ref)
                    except (OSError, ValueError, TypeError):
                        return 'COMMIT_OUTCOME_UNKNOWN'
                    if actual == candidate:
                        return 'completed'
                    return 'CREDENTIAL_SAVE_FAILED' if actual == baseline else 'COMMIT_OUTCOME_UNKNOWN'
                try:
                    actual = store.load(ref)
                except (OSError, ValueError, TypeError):
                    return 'COMMIT_OUTCOME_UNKNOWN'
                return 'completed' if actual == candidate else 'COMMIT_OUTCOME_UNKNOWN'
        except DPAPIUnavailable:
            return 'DPAPI_UNAVAILABLE'
        except (OSError, ValueError, KeyError, TypeError):
            return 'CREDENTIAL_SAVE_FAILED' if self.committing else 'CREDENTIAL_LOAD_FAILED'


class InteractionResult:
    def __init__(self, path, ident, home, device=None):
        script = Path(__file__).resolve().parents[1] / 'interaction_launcher.py'
        spec = importlib.util.spec_from_file_location('owner_ops_login_receipt', script)
        self.launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.launcher)
        self.path = self.launcher.validate_ui_result(path, ident)
        if self.path.exists():
            raise ValueError('Interaction result must be new')
        target, _ = self.launcher._target(home=home, device=device)
        with self.launcher._locked(self.path.parent):
            row = self.launcher._registry(self.path.parent)['records'][ident]
            if row['scope'] != self.launcher._scope(target, device) or row['device'] != device:
                raise ValueError('Interaction result does not belong to this device')
        self.ident = ident
        self.state = None

    def write(self, state, error_code=None):
        if self.state in {'completed', 'cancelled', 'failed'}:
            return
        if self.state is None and self.path.exists():
            raise ValueError('Interaction result was replaced')
        if self.state is not None:
            previous = json.loads(self.path.read_text(encoding='utf-8'))
            if previous.get('interaction_id') != self.ident or previous.get('state') != self.state:
                raise ValueError('Interaction result was replaced')
        self.launcher.write_ui_result(self.path, self.ident, state, error_code=error_code,
                                      configured=state == 'completed')
        self.state = state


def credential_window(parent, home, *, root_factory=None, device=None, interaction_result=None):
    import tkinter as tk
    from tkinter import ttk

    inventory = nodes = None
    prerequisite = None
    try:
        inventory = profile(home)
        nodes = ssh_devices(inventory)
        if not nodes or (device is not None and device not in nodes):
            prerequisite = 'PRIVATE_INVENTORY_REQUIRED'
    except (OSError, ValueError, KeyError, TypeError):
        prerequisite = 'PRIVATE_INVENTORY_REQUIRED'
    if prerequisite is None:
        try:
            load_verified_runtime(home)
        except (OSError, ValueError, ImportError):
            prerequisite = 'RUNTIME_REQUIRED'

    root = (root_factory or tk.Tk)() if parent is None else tk.Toplevel(parent)
    root.title('运维账号登录')
    root.geometry('620x315')
    frame = ttk.Frame(root, padding=20)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text='运维账号登录', font=('Microsoft YaHei UI', 17)).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 10))

    def receipt(state, code=None):
        if interaction_result is not None:
            interaction_result.write(state, code)

    if prerequisite:
        ttk.Label(frame, text=ERROR_MESSAGES[prerequisite], wraplength=540).grid(row=1, column=0, columnspan=2, pady=10)

        def unavailable():
            receipt('failed', prerequisite)

        ttk.Button(frame, text='关闭', command=root.destroy).grid(row=2, column=1, sticky='e')
        root.after(0, unavailable)
        if parent is None:
            root.mainloop()
        return

    store = Store(home)
    selected = tk.StringVar(value=device or next(iter(nodes)))
    username = tk.StringVar()
    key_path = tk.StringVar()
    password = tk.StringVar()
    message = tk.StringVar(value='正在读取当前凭据…')
    events = queue.Queue()
    baseline = None
    attempt = None
    closing = False
    completed = False
    blocked = False
    receipt_failed = False
    last_code = None
    poll_timer = None

    ttk.Label(frame, text='设备').grid(row=1, column=0, sticky='w', pady=4)
    combo = ttk.Combobox(frame, textvariable=selected, values=list(nodes), state='disabled' if device else 'readonly', width=42)
    combo.grid(row=1, column=1, sticky='ew', pady=4)
    entries = []
    for row, label, variable, masked in [(2, '用户名', username, False), (3, '私钥文件路径（可留空）', key_path, False),
                                         (4, '密码或私钥口令', password, True)]:
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky='w', pady=4)
        field = ttk.Entry(frame, textvariable=variable, show='●' if masked else '', width=45)
        field.grid(row=row, column=1, sticky='ew', pady=4)
        entries.append(field)
    ttk.Label(frame, textvariable=message, wraplength=530).grid(row=5, column=0, columnspan=2, sticky='w', pady=12)
    buttons = ttk.Frame(frame)
    buttons.grid(row=6, column=0, columnspan=2, sticky='ew')

    def safe_receipt(state, code=None):
        nonlocal receipt_failed
        try:
            receipt(state, code)
        except (OSError, ValueError):
            receipt_failed = True
            root.destroy()
            raise ValueError('UI_RECEIPT_FAILED') from None

    def refresh_controls():
        idle = attempt is None and not closing
        can_edit = idle and not completed and not blocked
        submit.configure(state='normal' if can_edit else 'disabled')
        combo.configure(state='readonly' if idle and not device and not completed and last_code != 'COMMIT_OUTCOME_UNKNOWN' else 'disabled')
        for field in entries:
            field.configure(state='normal' if can_edit else 'disabled')
        cancel.configure(state='normal' if attempt is not None and not closing else 'disabled')
        close_button.configure(text='完成' if completed else '关闭', state='disabled' if closing else 'normal')

    def choose(*_):
        nonlocal baseline, blocked, last_code
        if attempt is not None or completed or closing or last_code == 'COMMIT_OUTCOME_UNKNOWN':
            return
        node = nodes[selected.get()]
        password.set('')
        key_path.set('')
        username.set('')
        try:
            baseline = store.load(node['credential_ref'])
            if baseline is not None and not isinstance(baseline, dict):
                raise ValueError('Invalid saved credential record')
        except DPAPIUnavailable:
            blocked = True
            last_code = 'DPAPI_UNAVAILABLE'
            message.set(ERROR_MESSAGES['DPAPI_UNAVAILABLE'])
            safe_receipt('shown', 'DPAPI_UNAVAILABLE')
        except (OSError, ValueError, TypeError):
            blocked = True
            last_code = 'CREDENTIAL_LOAD_FAILED'
            message.set(ERROR_MESSAGES['CREDENTIAL_LOAD_FAILED'])
            safe_receipt('shown', 'CREDENTIAL_LOAD_FAILED')
        else:
            blocked = False
            last_code = None
            saved = baseline or {}
            username.set(saved.get('username', node.get('username', '')))
            key_path.set(saved.get('key_path', ''))
            message.set('已有加密凭据，可直接复用。仅在确需重新认证时输入新凭据。' if saved else
                        '请输入所选设备的账号与密码，或私钥路径。验证主机身份和账号后加密保存。')
        refresh_controls()

    def begin_attempt():
        nonlocal attempt
        if attempt is not None or blocked or completed or closing:
            return
        chosen = selected.get()
        candidate = {'username': username.get().strip()}
        path = key_path.get().strip()
        secret = password.get()
        if path:
            candidate.update(key_path=path, key_passphrase=secret or None)
        else:
            candidate['password'] = secret
        if not candidate['username'] or not (path or secret):
            message.set('请填写用户名，以及密码或私钥文件路径。')
            return
        if path and not Path(path).is_file():
            message.set('私钥文件路径不可用，请核对原文件。')
            return
        attempt = CredentialAttempt()
        running = attempt
        original = baseline
        password.set('')
        message.set('正在验证设备主机身份和账号…')
        refresh_controls()

        def worker():
            try:
                events.put(running.run(home, inventory, store, chosen, candidate, original))
            except Exception:
                events.put('COMMIT_OUTCOME_UNKNOWN' if running.committing else 'CREDENTIAL_LOAD_FAILED')
            finally:
                candidate.clear()

        threading.Thread(target=worker, daemon=True).start()

    def cancel_attempt():
        if attempt is not None:
            message.set('正在取消验证…' if attempt.cancel() else '正在完成原子保存和结果读回…')
            cancel.configure(state='disabled')

    def finish_close():
        if poll_timer is not None:
            root.after_cancel(poll_timer)
        if last_code == 'COMMIT_OUTCOME_UNKNOWN':
            safe_receipt('failed', last_code)
        else:
            safe_receipt('cancelled')
        root.destroy()

    def close():
        nonlocal closing
        if attempt is None:
            finish_close()
        else:
            closing = True
            cancel_attempt()
            refresh_controls()

    def poll():
        nonlocal attempt, completed, blocked, last_code, poll_timer
        poll_timer = None
        try:
            result = events.get_nowait()
        except queue.Empty:
            pass
        else:
            attempt = None
            if result == 'completed':
                completed = True
                last_code = None
                message.set('设备身份和账号已验证，凭据已加密保存。')
                safe_receipt('completed')
            else:
                last_code = result
                blocked = result in {'DPAPI_UNAVAILABLE', 'COMMIT_OUTCOME_UNKNOWN', 'CREDENTIAL_LOAD_FAILED'}
                message.set(ERROR_MESSAGES.get(result, ERROR_MESSAGES['AUTHENTICATION_CHECK_UNAVAILABLE']))
                safe_receipt('shown', result)
            if closing:
                finish_close()
                return
            refresh_controls()
        poll_timer = root.after(100, poll)

    submit = ttk.Button(buttons, text='验证并保存', command=begin_attempt)
    submit.pack(side='left', padx=(0, 8))
    cancel = ttk.Button(buttons, text='取消验证', command=cancel_attempt)
    cancel.pack(side='left')
    close_button = ttk.Button(buttons, text='关闭', command=close)
    close_button.pack(side='right')
    submit.configure(state='disabled')
    cancel.configure(state='disabled')
    for field in entries:
        field.configure(state='disabled')
    combo.bind('<<ComboboxSelected>>', choose)
    root.protocol('WM_DELETE_WINDOW', close)

    def begin():
        nonlocal poll_timer
        host = getattr(root, '_host', None)
        if host is not None and not host.shown:
            safe_receipt('failed', 'UI_FAILED')
            root.destroy()
            return
        safe_receipt('shown')
        if device is None:
            # On initial setup choose one missing SSH device. Other missing
            # targets remain available for their own later operations.
            for key, node in nodes.items():
                try:
                    if not store.load(node['credential_ref']):
                        selected.set(key)
                        break
                except (OSError, ValueError, TypeError):
                    selected.set(key)
                    break
        choose()
        poll_timer = root.after(100, poll)

    root.after(0, begin)
    if parent is None:
        root.mainloop()
        if receipt_failed:
            raise ValueError('UI_RECEIPT_FAILED')
