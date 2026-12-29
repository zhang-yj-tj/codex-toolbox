"""Gogs password login with durable, encrypted token-creation recovery."""
import base64
import json
import urllib.error
import urllib.request
import uuid

from .remote import Client, NoRedirect, origin, slug
from .state import Store, digest, lock


def password_login(home, server, username, password, *, commit=None):
    from .ui import save_login

    server, username = origin(server), slug(username)
    if not isinstance(password, str) or not password or any(c in password for c in '\r\n'):
        raise ValueError('AUTH_FAILED')
    operation = digest({'kind': 'gogs-password-login-v1', 'origin': server, 'login': username})
    endpoint = server + '/api/v1/users/' + username + '/tokens'
    basic_header = 'Basic ' + base64.b64encode((username + ':' + password).encode()).decode()
    opener = urllib.request.build_opener(NoRedirect())

    def request(method, payload=None, *, discard=False):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(endpoint, data=data, method=method, headers={
            'Authorization': basic_header, 'Accept': 'application/json',
            'Content-Type': 'application/json', 'User-Agent': 'codex-toolbox-git-publisher'})
        with opener.open(req, timeout=25) as response:
            if discard:
                return None
            data = response.read(2 * 1024 * 1024 + 1)
            if len(data) > 2 * 1024 * 1024:
                raise ValueError('GOGS_TOKEN_OUTCOME_UNKNOWN')
            return json.loads(data)

    with lock(home):
        store = Store(home)
        receipt = store.secure_load(operation)
        if receipt and receipt.get('state') == 'completed':
            account_id = digest({'origin': server, 'provider': 'gogs', 'login': username})[:24]
            existing = store.accounts()['accounts'].get(account_id)
            if existing and existing.get('token') and existing.get('provider') == 'gogs':
                try:
                    request('GET', discard=True)
                except urllib.error.HTTPError as error:
                    if error.code == 401:
                        raise ValueError('AUTH_EXPIRED') from None
                    if error.code == 403:
                        raise ValueError('PERMISSION_DENIED') from None
                    raise ValueError('API_UNAVAILABLE') from None
                except (OSError, ValueError):
                    raise ValueError('API_UNAVAILABLE') from None
                try:
                    identity = Client(existing).identity()
                except ValueError as error:
                    if not str(error).startswith('AUTH_EXPIRED:'):
                        raise
                else:
                    if identity != username:
                        raise ValueError('ACCOUNT_IDENTITY_MISMATCH')
                    return {key: value for key, value in existing.items() if key not in ('token', 'password')}
        if receipt and receipt.get('state') in ('requesting', 'issued'):
            token = receipt.get('token')
            try:
                tokens = request('GET', discard=bool(token))
            except urllib.error.HTTPError as error:
                if error.code == 401:
                    raise ValueError('AUTH_EXPIRED') from None
                if error.code == 403:
                    raise ValueError('PERMISSION_DENIED') from None
                raise ValueError('API_UNAVAILABLE') from None
            except (OSError, ValueError):
                raise ValueError('API_UNAVAILABLE') from None
            if not token:
                if not isinstance(tokens, list):
                    raise ValueError('API_INVALID_RESPONSE')
                matches = [item for item in tokens if isinstance(item, dict) and item.get('name') == receipt.get('name')]
                if len(matches) != 1 or not isinstance(matches[0].get('sha1'), str) or not matches[0]['sha1']:
                    raise ValueError('GOGS_TOKEN_OUTCOME_UNKNOWN')
                token = matches[0]['sha1']
        else:
            name = 'codex-git-publisher-' + uuid.uuid4().hex
            receipt = {'state': 'requesting', 'origin': server, 'login': username, 'name': name}
            store.secure_save(operation, receipt)
            try:
                created = request('POST', {'name': name})
            except urllib.error.HTTPError as error:
                if error.code in (400, 401, 403, 404, 422):
                    store.secure_save(operation, {**receipt, 'state': 'rejected'})
                    raise ValueError('AUTH_EXPIRED' if error.code == 401 else 'PERMISSION_DENIED') from None
                raise ValueError('GOGS_TOKEN_OUTCOME_UNKNOWN') from None
            except (OSError, ValueError):
                raise ValueError('GOGS_TOKEN_OUTCOME_UNKNOWN') from None
            if not isinstance(created, dict) or created.get('name') != name or not isinstance(created.get('sha1'), str) or not created['sha1']:
                raise ValueError('GOGS_TOKEN_OUTCOME_UNKNOWN')
            token = created['sha1']
        if any(c.isspace() for c in token):
            raise ValueError('GOGS_TOKEN_OUTCOME_UNKNOWN')
        store.secure_save(operation, {**receipt, 'state': 'issued', 'token': token})

    result = save_login(home, 'gogs', server, token, username, select=False, commit=commit)
    try:
        with lock(home):
            Store(home).secure_save(operation, {**receipt, 'state': 'completed'})
    except Exception:
        raise ValueError('COMMIT_OUTCOME_UNKNOWN') from None
    return result
