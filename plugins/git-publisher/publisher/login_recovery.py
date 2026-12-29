"""Reconcile abandoned local Git login windows, never an OAuth or Git operation."""
from contextlib import closing
import hashlib
import importlib.util
import math
import re
import os
import sqlite3
import time

from .state import Store, lock


def _gone(launcher, pid, started):
    return (type(pid) is int and 0 < pid < 2**32 and type(started) is int and
            0 < started < 2**64 and launcher._process(pid, started)[0] == 'gone')


def _controller_state(launcher, controller):
    # Use only the verified controller's receipt codec and its configured home.
    # No broker session is resumed, and no controller capability is requested.
    entry = launcher._file(controller / 'cowork/state.py')
    spec = importlib.util.spec_from_file_location('_publisher_cowork_receipt', entry)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.State()


def _closed_window(launcher, controller, ident):
    state = _controller_state(launcher, controller)
    database = launcher._file(state.home / 'broker.sqlite3')
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=.4)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        rows = db.execute(
            'SELECT s.state,s.mode,s.label,o.state,o.payload FROM sessions s '
            'LEFT JOIN operations o ON s.id=o.session AND o.request=? '
            'WHERE s.request=? LIMIT 2', (ident + '-launch', ident + '-session')).fetchall()
    if len(rows) != 1 or rows[0][:4] != ('closed', 'shared', 'git-publisher login', 'completed'):
        return False
    detail = state.unseal(rows[0][4])
    return (detail.get('started') is True and
            _gone(launcher, detail.get('pid'), detail.get('process_start')))


def _unchanged_store(launcher, target, created):
    # save_login always atomically replaces this file. For a legacy window
    # without a terminal receipt we require an existing, older, readable store.
    path = launcher._file(target / 'accounts.dpapi')
    before = path.stat()
    if before.st_mtime_ns >= int(created * 1_000_000_000):
        return False
    accounts = Store(target).accounts()
    if (not isinstance(accounts.get('accounts'), dict) or not accounts['accounts']
            or not isinstance(accounts.get('active'), dict) or not accounts.get('epoch')):
        return False
    if any(not isinstance(item, dict) or item.get('provider') not in {'gogs', 'gitea'}
           or item.get('origin') == 'https://github.com' for item in accounts['accounts'].values()):
        return False
    after = path.stat()
    return os.path.samestat(before, after) and before.st_mtime_ns == after.st_mtime_ns


def reconcile_closed_login(launcher, home, request_id):
    """Allow a fresh, empty account window only after proving the old one closed.

    Existing request IDs remain bound to the original record. Never replay a
    credential save, open OAuth, or infer that a provider authorization failed.
    """
    try:
        target, _ = launcher._target(home)
        scope = launcher._scope(target)
        key = launcher._request_hash(scope, request_id)
        root = launcher._root()
        if not root.is_dir():
            return None
        with launcher._locked(root):
            registry = launcher._registry(root)
            if key in registry['requests']:
                return None
            ident, row = launcher._lookup(registry, scope, key)
            if not row or ident in launcher._independent_logins(root, registry):
                return None
            if launcher._refresh(root, ident, row):
                launcher._save(root, registry)
            if (row['phase'] != 'finished' or row['state'] != 'unknown' or row['window_opened']
                    or row['error_code'] != 'WORKER_OUTCOME_UNKNOWN'
                    or not _gone(launcher, row['worker_pid'], row['worker_start'])):
                return None
            receipt = launcher._ui_result(root, ident)
            if (not receipt or receipt['state'] != 'shown' or receipt.get('configured') is not False
                    or receipt.get('error_code') or row['target'] != str(target)):
                return None
            snapshot = row.copy()
        controller = launcher.verify_controller(root.parent.parent)
        if not _closed_window(launcher, controller, ident):
            return None
        # Recheck under both locks after the potentially slow controller read.
        with lock(target), launcher._locked(root):
            registry = launcher._registry(root)
            if (key in registry['requests'] or launcher._lookup(registry, scope, key) != (ident, snapshot)
                    or launcher._ui_result(root, ident) != receipt
                    or not _unchanged_store(launcher, target, snapshot['created'])):
                return None
            # Keep the old UI receipt and every request association. Persist
            # evidence before changing only the local window lifecycle. A crash
            # between writes can finish only the exact same reconciliation.
            audit = root / (ident + '.closed.json')
            evidence = {'interaction_id': ident, 'original': snapshot, 'receipt': receipt,
                        'window_closed': True, 'local_save_observed': False,
                        'provider_outcome': 'unknown'}
            if audit.exists():
                if launcher._read(audit) != evidence:
                    return None
            else:
                launcher._atomic(audit, evidence, exclusive=True)
            registry['records'][ident].update(state='failed', error_code='WINDOW_CLOSED_WITHOUT_RECEIPT',
                                               updated=time.time())
            launcher._save(root, registry)
            return ident
    except Exception:
        # Unreadable broker/DPAPI, busy registry, unverified PID or malformed
        # records cannot authorize another window. The launcher retains its guard.
        return None


def _window_evidence(launcher, controller, ident):
    # Never select controller keys, session tickets or lease handles. The
    # sealed launch and native window observations carry process identities.
    state = _controller_state(launcher, controller)
    database = launcher._file(state.home / 'broker.sqlite3')
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=.4)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        rows = db.execute(
            'SELECT s.state,s.mode,s.label,o.state,o.payload,l.payload,l.expires,'
            '(SELECT COUNT(*) FROM operations WHERE session=s.id),'
            '(SELECT COUNT(*) FROM browser_owners WHERE session=s.id),'
            '(SELECT COUNT(*) FROM leases WHERE session=s.id) '
            'FROM sessions s LEFT JOIN operations o ON o.session=s.id AND o.request=? '
            'LEFT JOIN leases l ON l.session=s.id WHERE s.request=? LIMIT 2',
            (ident + '-launch', ident + '-session')).fetchall()
    if len(rows) != 1:
        return None
    status, mode, label, operation, payload, window, expires, operations, owners, leases = rows[0]
    if ((mode, label, operation, operations, owners) != ('shared', 'git-publisher login', 'completed', 1, 0)
            or status not in ('open', 'closed')):
        return None
    detail = state.unseal(payload)
    pid, start = detail.get('pid'), detail.get('process_start')
    if detail.get('started') is not True or not _gone(launcher, pid, start):
        return None
    if status == 'open':
        if (leases != 1 or type(expires) not in (float, int) or not math.isfinite(expires)
                or not 0 < expires < time.time()):
            return None
        observed = state.unseal(window)
        if (observed.get('pid') != pid or observed.get('process_start') != start
                or not re.fullmatch(r'CoWorkTkHost_[0-9]+', observed.get('class', ''))):
            return None
    elif leases or window is not None or expires is not None:
        return None
    return status, pid, start, expires, hashlib.sha256(payload).digest()


def _store_snapshot(launcher, target):
    # A timestamp cannot attribute a past write to the dead UI. Compare the
    # current, readable store twice and keep its epoch entirely in memory.
    path = launcher._file(target / 'accounts.dpapi')
    before = path.stat()
    vault = Store(target).accounts()
    accounts, active = vault.get('accounts'), vault.get('active')
    if (not isinstance(accounts, dict) or not accounts or not isinstance(active, dict)
            or not isinstance(vault.get('epoch'), str) or not vault['epoch']
            or any(not isinstance(item, dict) or item.get('id') != key
                   or item.get('provider') not in {'github', 'gogs', 'gitea'}
                   or not item.get('login') or not item.get('origin') for key, item in accounts.items())
            or any(accounts.get(key, {}).get('origin') != origin for origin, key in active.items())):
        return None
    after = path.stat()
    if not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns:
        return None
    return after.st_dev, after.st_ino, after.st_mtime_ns, vault['epoch']


class IndependentLogin:
    '''Proof for a single fresh blank form, independent of the old provider outcome.'''

    def __init__(self, launcher, ident):
        self.launcher = launcher
        self.ident = ident
        self.snapshot = None

    def verify(self, root, controller):
        try:
            self.evidence = _window_evidence(self.launcher, controller, self.ident)
            if not self.evidence:
                raise ValueError
        except Exception:
            raise self.launcher.InteractionError('LOGIN_RECOVERY_UNVERIFIED') from None

    def guard(self, target):
        return lock(target)

    def observe(self, root, target, row, controller):
        # Recheck both receipts, the vault and process identities under both
        # locks immediately before reserving. Any intervening change fails closed.
        launcher, ident = self.launcher, self.ident
        try:
            receipt = launcher._ui_result(root, ident)
            if (row['target'] != str(target) or row['state'] != 'unknown' or row['phase'] != 'finished'
                    or row['window_opened'] or not _gone(launcher, row['worker_pid'], row['worker_start'])
                    or not receipt or 'error_code' in receipt
                    or not row['created'] <= row['updated'] < time.time()):
                raise ValueError
            if row['error_code'] == 'WORKER_OUTCOME_UNKNOWN':
                if (receipt['state'] != 'shown' or receipt.get('configured') is not False
                        or row['updated'] >= time.time() - 300):
                    raise ValueError
            elif row['error_code'] == 'WINDOW_OBSERVATION_UNKNOWN':
                # A durable success is evidence only of the local UI's terminal
                # report. Keep the original monitor and provider outcomes unknown.
                if receipt['state'] != 'completed' or receipt.get('configured') is not True:
                    raise ValueError
            else:
                raise ValueError
            store = _store_snapshot(launcher, target)
            if not store:
                raise ValueError
            current = (row.copy(), receipt, store)
            if controller is None:
                self.snapshot = current
                return None
            if self.snapshot != current:
                raise ValueError
            evidence = _window_evidence(launcher, controller, ident)
            if evidence != self.evidence or (row['worker_pid'], row['worker_start']) == evidence[1:3]:
                raise ValueError
            if row['error_code'] == 'WINDOW_OBSERVATION_UNKNOWN' and evidence[0] != 'closed':
                raise ValueError
            return 'mtime_since_start' if store[2] >= int(row['created'] * 1_000_000_000) else 'mtime_before_start'
        except Exception:
            raise launcher.InteractionError('LOGIN_RECOVERY_UNVERIFIED') from None


def bound_login(launcher, home, request_id):
    """Exact historical requests outrank credential reuse after recovery."""
    target, _ = launcher._target(home)
    key = launcher._request_hash(launcher._scope(target), request_id)
    root = launcher._root()
    if not root.is_dir():
        return None
    with launcher._locked(root):
        registry = launcher._registry(root)
        ident = registry['requests'].get(key)
        if not ident:
            return None
        row = registry['records'][ident]
        exited = launcher._independent_logins(root, registry)
        if ident in exited or any(audit['successor'] == ident for audit in exited.values()):
            return launcher._public(ident, row, reused=True)
    return None


def independent_login(launcher, home, request_id, ident):
    if not isinstance(ident, str) or not launcher.ID.fullmatch(ident) or not request_id or request_id == ident:
        raise ValueError('INVALID_LOGIN_ARGUMENTS')
    # A leftover GCM process can finish only its private temporary handoff.
    # Never consult it, infer authorization failure, or prefill a credential.
    result = launcher.launch(home=home, request_id=request_id, recovery=IndependentLogin(launcher, ident))
    result.update(previous_interaction_id=ident, previous_provider_outcome='unknown', automatic_retry=False)
    return result
