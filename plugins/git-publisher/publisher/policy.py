"""Persist the owner's confirmed publication scope, independently of login defaults."""
from .state import Store,digest,lock

def configured(store):
    value=store.load('publication-platforms')
    if not value or not value.get('platforms'):
        raise ValueError('PUBLICATION_PLATFORMS_REQUIRED: confirm the one-time list of platforms and accounts')
    return value['platforms']

def status(store):
    value=store.load('publication-platforms')
    return {'configured':bool(value),'platforms':value['platforms'] if value else [],'saved_accounts':store.list_accounts()['accounts']}

def configure(home,account_ids,confirmation_digest=None):
    store=Store(home)
    with lock(home):
        if not account_ids or len(set(account_ids))!=len(account_ids):raise ValueError('Select the account on each actual publication platform')
        saved=store.accounts()['accounts'];platforms=[]
        for ident in account_ids:
            account=saved.get(ident)
            if not account:raise ValueError('ACCOUNT_UNAVAILABLE: select a saved account')
            platforms.append({key:account[key] for key in ('id','origin','provider','login')})
        if len({account['origin'] for account in platforms})!=len(platforms):raise ValueError('Select one account per platform origin')
        platforms.sort(key=lambda account:account['origin'])
        value={'platforms':platforms};signature=digest(value)
        if store.load('publication-platforms')==value:
            return {'configured':True,**value,'confirmation_digest':signature}
        if confirmation_digest is None:
            return {'configured':False,'requires_confirmation':True,**value,'confirmation_digest':signature}
        if confirmation_digest!=signature:raise ValueError('PLATFORM_CONFIRMATION_CHANGED: verify the selected platform identities')
        store.save('publication-platforms',value)
        return {'configured':True,**value,'confirmation_digest':signature}

def scope(store,platforms=None):
    choices=configured(store)
    if platforms is not None:
        if not platforms or any(not any(value in (choice['origin'],choice['provider']) for choice in choices) for value in platforms):
            raise ValueError('PLATFORM_NOT_CONFIGURED: select a subset of the confirmed publication platforms')
        if any(sum(choice['provider']==value for choice in choices)>1 for value in platforms):raise ValueError('PLATFORM_SELECTOR_AMBIGUOUS: use exact platform origins')
        choices=[choice for choice in choices if any(value in (choice['origin'],choice['provider']) for value in platforms)]
    saved=store.accounts()['accounts']
    for choice in choices:
        account=saved.get(choice['id'])
        if not account or any(account[key]!=choice[key] for key in ('origin','provider','login')):
            raise ValueError('ACCOUNT_UNAVAILABLE: restore the selected account for '+choice['origin'])
    return choices

def unbound_origins(store,targets):
    value=store.load('publication-platforms')
    if not value:return []
    return sorted({choice['origin'] for choice in value['platforms']}-{target['origin'] for target in targets})

def select_targets(store,targets,platforms):
    choices=scope(store,platforms)
    selected=[]
    for choice in choices:
        target=next((target for target in targets if target['origin']==choice['origin']),None)
        if not target:
            raise ValueError('PROJECT_TARGETS_REQUIRED: configure the project repository for '+choice['origin'])
        if target['account_id']!=choice['id']:
            raise ValueError('PROJECT_ACCOUNT_MISMATCH: align the existing project identity with the confirmed platform account for '+choice['origin'])
        selected.append(target)
    return selected
