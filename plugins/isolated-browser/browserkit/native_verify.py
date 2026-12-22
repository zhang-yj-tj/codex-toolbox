"""Sequential first-use import verification, with aggregate-only local receipts."""
import re
import time
import uuid

from . import VERSION
from .auth import AUTH_PROTOCOL, Sources
from .chrome_load import MISSING_HINT
from .runtime import Driver
from .state import atomic, lease, plain, read


VERIFICATION_PROTOCOL = 1
BATCH_TIMEOUT = 180
SOURCE_TIMEOUT = 58
CLEANUP_RESERVE = 24
MIN_START_TIME = 45
COUNT_FIELDS = ('received_count', 'snapshot_valid_count', 'imported_count', 'expired_count',
                'duplicate_count', 'browser_rejected_count', 'browser_adjusted_count')
SCOPE_FIELDS = ('scope_verified_count', 'scope_verified_host_only_count', 'scope_verified_domain_count',
                'scope_verified_partitioned_count', 'scope_verified_unpartitioned_count')
SKIP_REASONS = {'invalid_record', 'invalid_attributes', 'invalid_flags', 'invalid_expiry', 'invalid_same_site',
                'unsupported_first_party_domain', 'unsupported_partition_key'}
ERROR_CODES = {'LOGIN_SOURCE_NOT_READY', 'LOGIN_SOURCE_DISABLED', 'LOGIN_SOURCE_PAIRING_INCOMPLETE',
               'LOGIN_SOURCE_REFRESH_TIMEOUT', 'AUTH_SERVICE_UPGRADE_REQUIRED', 'AUTH_SERVICE_START_FAILED',
               'AUTH_PORT_IN_USE', 'AUTH_RUNTIME_CHANGED', 'DPAPI_UNAVAILABLE', 'SESSION_CREATE_DEADLINE', 'SESSION_CREATE_TIMEOUT',
               'BROWSER_RUNTIME_RELOAD_REQUIRED',
               'BROWSER_CALL_TIMEOUT', 'BROWSER_PIPE_FAILED', 'BROWSER_WORKER_EXITED', 'BROWSER_TRANSPORT_ENDED',
               'VERIFICATION_DEADLINE', 'VERIFICATION_READBACK_MISMATCH', 'VERIFICATION_NO_COOKIES_IMPORTED',
               'VERIFICATION_CLEANUP_FAILED', 'VERIFICATION_FAILED', 'VERIFICATION_SOURCE_UNKNOWN'}


def receipts_path(home):
    return plain(home) / 'source-verification.json'


def receipt_store(home):
    value = read(receipts_path(home), {'sources': {}})
    if not isinstance(value, dict) or not isinstance(value.get('sources'), dict):
        raise ValueError('VERIFICATION_STATE_INVALID')
    return value


def clean_counts(value):
    if not isinstance(value, dict) or any(type(value.get(key)) is not int or value[key] < 0 for key in COUNT_FIELDS):
        raise ValueError('VERIFICATION_READBACK_MISMATCH')
    skips = value.get('snapshot_skipped_counts')
    if not isinstance(skips, dict) or any(key not in SKIP_REASONS or type(amount) is not int or amount < 0 for key, amount in skips.items()):
        raise ValueError('VERIFICATION_READBACK_MISMATCH')
    counts = {key: value[key] for key in COUNT_FIELDS} | {'snapshot_skipped_counts': dict(skips)}
    if (counts['received_count'] != counts['snapshot_valid_count'] + sum(skips.values()) or
            counts['snapshot_valid_count'] != sum(counts[key] for key in COUNT_FIELDS[2:])):
        raise ValueError('VERIFICATION_READBACK_MISMATCH')
    # Older receipts have no scope group. A new partial or inconsistent group
    # must never be presented as verification of the original cookie scope.
    if any(key in value for key in SCOPE_FIELDS):
        if any(type(value.get(key)) is not int or value[key] < 0 for key in SCOPE_FIELDS):
            raise ValueError('VERIFICATION_READBACK_MISMATCH')
        scope = {key:value[key] for key in SCOPE_FIELDS}
        verified = scope['scope_verified_count']
        if (verified != counts['imported_count'] or
                scope['scope_verified_host_only_count'] + scope['scope_verified_domain_count'] != verified or
                scope['scope_verified_partitioned_count'] + scope['scope_verified_unpartitioned_count'] != verified):
            raise ValueError('VERIFICATION_READBACK_MISMATCH')
        counts.update(scope)
    return counts


def current_receipt(record):
    from .native import PROTOCOL
    if (not isinstance(record, dict) or record.get('plugin_version') != VERSION or
            record.get('verification_protocol') != VERIFICATION_PROTOCOL or record.get('snapshot_protocol') != AUTH_PROTOCOL or record.get('native_protocol') != PROTOCOL or
            record.get('state') not in {'verified', 'partial', 'failed', 'empty', 'not_tested'} or
            type(record.get('checked_at')) not in (int, float)):
        return None
    result = {key: record[key] for key in ('state', 'checked_at')}
    revision = record.get('snapshot_revision')
    if type(revision) is int and revision >= 0:
        result['snapshot_revision'] = revision
    if 'counts' in record:
        try:
            result['counts'] = clean_counts(record['counts'])
        except ValueError:
            return None
    if record['state'] in {'verified', 'partial', 'empty'}:
        counts = result.get('counts')
        if not counts or result.get('snapshot_revision', 0) <= 0:
            return None
        received, imported = counts['received_count'], counts['imported_count']
        expected = 'empty' if not received else 'verified' if imported == received else 'partial' if imported else 'failed'
        if expected != record['state']:
            return None
    if record.get('error') in ERROR_CODES:
        result['error'] = record['error']
    if result.get('error') == 'LOGIN_SOURCE_REFRESH_TIMEOUT' and record.get('diagnostic') == MISSING_HINT:
        result['diagnostic'] = MISSING_HINT
    return result


def source_list(home, ids=None, source_rows=None):
    rows = source_rows if source_rows is not None else Sources(home).list()
    if ids is None:
        return rows
    if not isinstance(ids, list) or not ids or any(not isinstance(ident, str) or not re.fullmatch(r'[a-f0-9]{32}', ident) for ident in ids):
        raise ValueError('VERIFICATION_SOURCE_ID_INVALID')
    by_id = {row['id']: row for row in rows}
    return [by_id.get(ident, {'id': ident, 'unknown': True}) for ident in dict.fromkeys(ids)]


def row_status(source, store, *, recheck=False, retry_unstarted=False):
    ident = source['id']
    if source.get('unknown'):
        return {'source_id': ident, 'state': 'failed', 'error': 'VERIFICATION_SOURCE_UNKNOWN'}
    row = {'source_id': ident, 'label': source['label'], 'browser': source.get('browser')}
    if not source['enabled']:
        return row | {'state': 'disabled'}
    if source['synced_at'] is None:
        return row | {'state': 'awaiting_extension'}
    if not source['cookie_count']:
        return row | {'state': 'empty', 'snapshot_revision': source.get('revision', 0)}
    if not recheck:
        previous = current_receipt(store['sources'].get(ident))
        if (previous and (previous['state'] != 'empty' or source.get('revision', 0) <= previous.get('snapshot_revision', 0)) and
                (previous['state'] != 'not_tested' or not retry_unstarted)):
            return row | previous
    return row | {'state': 'pending'}


def summarize(rows):
    counts = {}
    for row in rows:
        state = row['state']
        counts[state] = counts.get(state, 0) + 1
    # Older releases could create a source before any extension was installed. Retain the
    # placeholder in status, but it has never been an installed login source to verify.
    active = {row['state'] for row in rows if row['state'] != 'disabled' and
              not (row['state'] == 'awaiting_extension' and row.get('browser') is None)}
    if active == {'verified'}:
        state = 'ready'
    elif active == {'empty'}:
        state = 'empty'
    elif active == {'failed'}:
        state = 'failed'
    elif not active or active <= {'pending', 'awaiting_extension', 'not_tested'}:
        state = 'pending'
    else:
        state = 'partial'
    return {'state': state, 'verification_ready': state == 'ready', 'sources': rows, 'counts': counts}


def verification_status(home, *, source_rows=None):
    """Read prior aggregate receipts and source metadata, without a refresh or process launch."""
    store = receipt_store(home)
    return summarize([row_status(source, store) for source in source_list(home, source_rows=source_rows)])


def error_code(error):
    code = str(error).split(':', 1)[0] if isinstance(error, ValueError) else ''
    return code if code in ERROR_CODES else 'VERIFICATION_FAILED'


def actual_import(created, readback):
    first, second = created.get('cookie_import'), readback.get('cookie_import')
    if (not isinstance(first, dict) or first != second or type(first.get('snapshot_revision')) is not int or
            first['snapshot_revision'] <= 0 or not created.get('cookie_snapshot_time') or
            created['cookie_snapshot_time'] != readback.get('cookie_snapshot_time')):
        raise ValueError('VERIFICATION_READBACK_MISMATCH')
    counts = clean_counts(first)
    received, imported = counts['received_count'], counts['imported_count']
    expected = 'empty_snapshot' if not received else 'complete' if imported == received else 'partial' if imported else 'no_cookies_imported'
    if first.get('state') != expected:
        raise ValueError('VERIFICATION_READBACK_MISMATCH')
    state = {'empty_snapshot': 'empty', 'complete': 'verified', 'partial': 'partial', 'no_cookies_imported': 'failed'}[expected]
    result = {'state': state, 'snapshot_revision': first['snapshot_revision'], 'counts': counts}
    if expected == 'no_cookies_imported':
        result['error'] = 'VERIFICATION_NO_COOKIES_IMPORTED'
    return result


def verify_one(home, source_id, deadline, driver_factory):
    # A separate Driver owns only this test worker and the one verification context.
    driver = None
    session = None
    result = None
    try:
        driver = driver_factory(home)
        operation_deadline = min(time.monotonic() + SOURCE_TIMEOUT, deadline - CLEANUP_RESERVE)
        ticket = driver.call('prepare_session', {}, timeout=min(10, max(.1, operation_deadline - time.monotonic())))
        created = driver.new(source_id=source_id, session_ticket=ticket['session_ticket'], request_id=uuid.uuid4().hex,
                             headless=True, enable_extensions=False, _deadline=operation_deadline)
        session = {'session_id': created['session_id'], 'session_key': created['session_key']}
        if created.get('source_id') != source_id or created.get('closed'):
            raise ValueError('VERIFICATION_READBACK_MISMATCH')
        status = driver.call('session_status', session, timeout=min(5, max(.1, operation_deadline - time.monotonic())))
        if status.get('session_id') != session['session_id'] or status.get('closed'):
            raise ValueError('VERIFICATION_READBACK_MISMATCH')
        result = actual_import(created, status)
    except Exception as error:
        result = {'state': 'failed', 'error': error_code(error)}
        if result['error'] == 'LOGIN_SOURCE_REFRESH_TIMEOUT' and MISSING_HINT in str(error):
            result['diagnostic'] = MISSING_HINT
    finally:
        if session is not None:
            try:
                driver.call('close_session', session, timeout=min(8, max(.1, deadline - time.monotonic() - 16)))
            except Exception:
                # Closing the dedicated worker below is the fallback even if its creation/close response was lost.
                pass
        if driver is not None:
            try:
                driver.close()
            except Exception:
                result = (result or {}) | {'state': 'failed', 'error': 'VERIFICATION_CLEANUP_FAILED'}
    return result


def verify_sources(home, source_ids=None, *, recheck=False, timeout=BATCH_TIMEOUT, driver_factory=Driver):
    """Try each enabled, non-empty synchronized source once per plugin version unless explicitly rechecking."""
    if not isinstance(recheck, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= BATCH_TIMEOUT:
        raise ValueError('VERIFICATION_ARGUMENT_INVALID')
    initial = source_list(home, source_ids)
    if not initial:
        return summarize([])
    deadline = time.monotonic() + timeout
    from .native import PROTOCOL
    try:
        with lease(home, 'source-verification', timeout=.1):
            store = receipt_store(home)
            results = []
            for source in initial:
                # A source can be stopped or refreshed since the batch started.
                current = source_list(home, [source['id']])[0]
                row = row_status(current, store, recheck=recheck, retry_unstarted=True)
                if row['state'] != 'pending':
                    results.append(row)
                    continue
                if time.monotonic() + MIN_START_TIME >= deadline:
                    result = {'state': 'not_tested', 'error': 'VERIFICATION_DEADLINE'}
                else:
                    result = verify_one(home, source['id'], deadline, driver_factory)
                if result.get('error') == 'LOGIN_SOURCE_DISABLED':
                    results.append(row | {'state': 'disabled'})
                    continue
                # Store only counts, safe classifications and source identity (as the dictionary key).
                stored = result | {'checked_at': time.time(), 'plugin_version': VERSION,
                                   'verification_protocol': VERIFICATION_PROTOCOL, 'snapshot_protocol': AUTH_PROTOCOL,
                                   'native_protocol': PROTOCOL}
                if 'snapshot_revision' not in stored:
                    stored['snapshot_revision'] = current.get('revision', 0)
                store['sources'][source['id']] = stored
                atomic(receipts_path(home), store)
                results.append(row | current_receipt(stored))
            return summarize(results)
    except ValueError as error:
        if not str(error).startswith('BUSY:'):
            raise
        return summarize([row_status(source, receipt_store(home)) for source in initial]) | {'state': 'busy', 'verification_ready': False}
