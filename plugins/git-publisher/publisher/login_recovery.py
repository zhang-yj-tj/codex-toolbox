"""Reconcile abandoned local Git login windows, never an OAuth or Git operation."""
from contextlib import closing
import importlib.util
import os
import sqlite3
import time

from .state import Store, lock


def _gone(launcher, pid, started):
    return (type(pid) is int and 0 < pid < 2**32 and type(started) is int and
            0 < started < 2**64 and launcher._process(pid, started)[0] == 'gone')


def _closed_window(launcher, controller, ident):
    # Use only the verified controller's receipt codec and its configured home.
    # No broker session is resumed, and no controller capability is requested.
    entry = launcher._file(controller / 'cowork/state.py')
    spec = importlib.util.spec_from_file_location('_publisher_cowork_receipt', entry)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    state = module.State()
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
            if not row:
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
